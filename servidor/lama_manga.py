"""Gerador LaMa (FFC-ResNet) em PyTorch puro, para carregar `lama-manga.safetensors`.

Modelo: mayocream/lama-manga (MIT) — Big-LaMa ajustado para mangá/anime
(origem: Sanster/models "anime-manga-big-lama"). O arquivo é só um state dict
(chaves "model.N...."), então a arquitetura precisa existir aqui.

Arquitetura: FFCResNetGenerator do LaMa (Suvorov et al., saicinpainting, Apache-2.0),
na configuração big-lama: 4 canais de entrada (imagem com buraco + máscara),
3 descidas, 18 blocos residuais FFC (ratio 0.75, sem LFU), saída sigmoid.
Porte mínimo feito a partir do uso em MangaTranslator (Apache-2.0), que carrega o
mesmo checkpoint via spandrel; aqui sem dependência nova.

Entrada: rgb float [0,1] com o buraco zerado + máscara {0,1}; lado múltiplo de 8
(o servidor completa com reflect). Saída: rgb [0,1] da imagem INTEIRA (crua, sem
colar o original fora da máscara) — útil para medir o desvio de tom.
"""
from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn as nn


class _FourierUnit(nn.Module):
    def __init__(self, cin: int, cout: int):
        super().__init__()
        self.conv_layer = nn.Conv2d(cin * 2, cout * 2, 1, bias=False)
        self.bn = nn.BatchNorm2d(cout * 2)
        self.relu = nn.ReLU(inplace=True)

    def forward(self, x):
        b = x.shape[0]
        h, w = x.shape[-2:]
        f = torch.fft.rfftn(x, dim=(-2, -1), norm="ortho")
        f = torch.stack((f.real, f.imag), dim=-1).permute(0, 1, 4, 2, 3).contiguous()
        f = f.view(b, -1, *f.shape[3:])
        f = self.relu(self.bn(self.conv_layer(f)))
        f = f.view(b, -1, 2, *f.shape[2:]).permute(0, 1, 3, 4, 2).contiguous()
        f = torch.complex(f[..., 0], f[..., 1])
        return torch.fft.irfftn(f, s=(h, w), dim=(-2, -1), norm="ortho")


class _SpectralTransform(nn.Module):
    def __init__(self, cin: int, cout: int):
        super().__init__()
        self.conv1 = nn.Sequential(nn.Conv2d(cin, cout // 2, 1, bias=False),
                                   nn.BatchNorm2d(cout // 2), nn.ReLU(inplace=True))
        self.fu = _FourierUnit(cout // 2, cout // 2)
        self.conv2 = nn.Conv2d(cout // 2, cout, 1, bias=False)

    def forward(self, x):
        x = self.conv1(x)
        return self.conv2(x + self.fu(x))


class _FFC(nn.Module):
    """Convolução de Fourier rápida: ramo local (conv) + ramo global (espectral)."""

    def __init__(self, cin, cout, k, gin, gout, stride=1, padding=0):
        super().__init__()
        in_g = int(cin * gin)
        in_l = cin - in_g
        out_g = int(cout * gout)
        out_l = cout - out_g
        self.gout = gout

        def conv(a, b):
            if a == 0 or b == 0:
                return None
            return nn.Conv2d(a, b, k, stride, padding, bias=False, padding_mode="reflect")

        self.convl2l = conv(in_l, out_l)
        self.convl2g = conv(in_l, out_g)
        self.convg2l = conv(in_g, out_l)
        self.convg2g = _SpectralTransform(in_g, out_g) if in_g and out_g else None

    def forward(self, x_l, x_g):
        out_l = out_g = None
        if self.gout != 1:
            out_l = self.convl2l(x_l)
            if self.convg2l is not None and x_g is not None:
                out_l = out_l + self.convg2l(x_g)
        if self.gout != 0:
            out_g = self.convl2g(x_l)
            if self.convg2g is not None and x_g is not None:
                out_g = out_g + self.convg2g(x_g)
        return out_l, out_g


class _FFCBnAct(nn.Module):
    def __init__(self, cin, cout, k, gin=0.0, gout=0.0, stride=1, padding=0):
        super().__init__()
        self.ffc = _FFC(cin, cout, k, gin, gout, stride, padding)
        out_g = int(cout * gout)
        self.bn_l = nn.BatchNorm2d(cout - out_g) if gout != 1 else None
        self.bn_g = nn.BatchNorm2d(out_g) if gout != 0 else None
        self.act = nn.ReLU(inplace=True)

    def forward(self, x_l, x_g=None):
        x_l, x_g = self.ffc(x_l, x_g)
        if x_l is not None:
            x_l = self.act(self.bn_l(x_l))
        if x_g is not None:
            x_g = self.act(self.bn_g(x_g))
        return x_l, x_g


class _FFCResBlock(nn.Module):
    def __init__(self, dim, ratio=0.75):
        super().__init__()
        self.conv1 = _FFCBnAct(dim, dim, 3, ratio, ratio, padding=1)
        self.conv2 = _FFCBnAct(dim, dim, 3, ratio, ratio, padding=1)

    def forward(self, x_l, x_g):
        l, g = self.conv1(x_l, x_g)
        l, g = self.conv2(l, g)
        return x_l + l, x_g + g


class LamaGerador(nn.Module):
    """FFCResNetGenerator (big-lama). Índices de `model` batem com o checkpoint."""

    def __init__(self, cin=4, cout=3, ngf=64, n_down=3, n_blocos=18, max_feat=1024, ratio=0.75):
        super().__init__()
        camadas: list[nn.Module] = [nn.ReflectionPad2d(3), _FFCBnAct(cin, ngf, 7)]
        for i in range(n_down):
            a = min(max_feat, ngf * 2 ** i)
            b = min(max_feat, ngf * 2 ** (i + 1))
            gout = ratio if i == n_down - 1 else 0.0
            camadas.append(_FFCBnAct(a, b, 3, 0.0, gout, stride=2, padding=1))
        dim = min(max_feat, ngf * 2 ** n_down)
        camadas += [_FFCResBlock(dim, ratio) for _ in range(n_blocos)]
        camadas.append(nn.Identity())  # ConcatTupleLayer (feito no forward)
        for i in range(n_down):
            m = 2 ** (n_down - i)
            a, b = min(max_feat, ngf * m), min(max_feat, ngf * m // 2)
            camadas += [nn.ConvTranspose2d(a, b, 3, stride=2, padding=1, output_padding=1),
                        nn.BatchNorm2d(b), nn.ReLU(inplace=True)]
        camadas += [nn.ReflectionPad2d(3), nn.Conv2d(ngf, cout, 7), nn.Sigmoid()]
        self.model = nn.Sequential(*camadas)
        self._ini = 2 + n_down              # primeiro bloco residual
        self._fim = self._ini + n_blocos    # ConcatTupleLayer

    def forward(self, img: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        """img [B,3,H,W] em [0,1]; mask [B,1,H,W] em {0,1}; H,W múltiplos de 8."""
        x = torch.cat([img * (1 - mask), mask], dim=1)
        x = self.model[0](x)
        l, g = None, None
        for i in range(1, self._ini):
            l, g = self.model[i](x if i == 1 else l, g)
        for i in range(self._ini, self._fim):
            l, g = self.model[i](l, g)
        x = torch.cat([l, g], dim=1)
        for camada in self.model[self._fim + 1:]:
            x = camada(x)
        return x


def carregar(pasta: Path) -> tuple[LamaGerador, int]:
    """Lê config.json + lama-manga.safetensors. Retorna (modelo em CPU, múltiplo de pad)."""
    from safetensors.torch import load_file

    cfg = json.loads((pasta / "config.json").read_text())
    modelo = LamaGerador(cin=cfg.get("input_channels", 4), cout=cfg.get("output_channels", 3),
                         ngf=cfg.get("base_features", 64), n_down=cfg.get("downsampling_stages", 3),
                         n_blocos=cfg.get("residual_blocks", 18), max_feat=cfg.get("max_features", 1024))
    estado = load_file(str(pasta / "lama-manga.safetensors"))
    modelo.load_state_dict(estado, strict=True)
    return modelo.float().eval(), int(cfg.get("pad_multiple", 8))
