"""Etapa 2c-3: escreve a tradução dentro do balão.

- Área útil do balão (da limpeza) encolhida por uma margem interna (respiro).
- Cada linha usa a largura que o balão tem naquela altura (acompanha a forma).
- Começa no tamanho da letra original e diminui até tudo caber.
- Cor, contorno, inclinação e espaçamento entre letras copiados do original.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import fontes

MIN_REL = 0.45      # menor fonte = 45% do tamanho original
ENTRELINHA = 1.12


def _spans(inner: np.ndarray, y1: int, y2: int, cx: int) -> tuple[int, int] | None:
    """Intervalo horizontal livre comum às linhas y1..y2, em volta de cx."""
    esq, dir_ = -10**9, 10**9
    h, w = inner.shape
    for y in range(max(0, y1), min(h, y2)):
        row = inner[y]
        if not row[cx]:
            # procura o trecho livre mais próximo do centro
            livres = np.nonzero(row)[0]
            if len(livres) == 0:
                return None
            c = livres[np.argmin(np.abs(livres - cx))]
        else:
            c = cx
        l = c
        while l > 0 and row[l - 1]:
            l -= 1
        r = c
        while r < w - 1 and row[r + 1]:
            r += 1
        esq, dir_ = max(esq, l), min(dir_, r)
        if dir_ <= esq:
            return None
    if y2 <= y1:
        return None
    return esq, dir_


def _largura(fonte, txt: str, track: float, stroke: int) -> float:
    return fonte.getlength(txt) + track * max(0, len(txt) - 1) + 2 * stroke


def _quebrar(palavras: list[str], larguras: list[float], medir) -> list[str] | None:
    linhas, i = [], 0
    for W in larguras:
        if i >= len(palavras):
            break
        atual = palavras[i]
        if medir(atual) > W:
            return None
        i += 1
        while i < len(palavras) and medir(atual + " " + palavras[i]) <= W:
            atual += " " + palavras[i]
            i += 1
        linhas.append(atual)
    return linhas if i >= len(palavras) else None


def _quebrar_n(palavras: list[str], larguras: list[float], medir) -> list[str] | None:
    """Quebra em exatamente len(larguras) linhas, o mais equilibrado possível."""
    n = len(larguras)
    for f in np.linspace(0.3, 1.0, 15):
        r = _quebrar(palavras, [W * f for W in larguras], medir)
        if r is not None and len(r) == n:
            return r
    return None


def _hifenizar(palavras: list[str], max_chars: int) -> list[str]:
    out = []
    for p in palavras:
        while len(p) > max_chars:
            out.append(p[:max_chars - 1] + "-")
            p = p[max_chars - 1:]
        out.append(p)
    return out


def layout(util: np.ndarray, texto: str, estilo: dict, n_original: int = 0, centro: tuple | None = None) -> dict | None:
    """Tenta com a margem cheia; se não couber, reduz a margem aos poucos."""
    for fator in (1.0, 0.6, 0.3):
        plano = _layout(util, texto, estilo, n_original, fator, centro)
        if plano is not None:
            plano["margem"] = fator
            return plano
    return None


def _layout(util: np.ndarray, texto: str, estilo: dict, n_original: int, fator_pad: float,
            centro: tuple | None = None) -> dict | None:
    """Acha tamanho de fonte e linhas que cabem. Retorna plano de desenho."""
    ys, xs = np.nonzero(util)
    if len(xs) == 0:
        return None
    bx1, by1, bx2, by2 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    bw, bh = bx2 - bx1, by2 - by1
    pad = max(3, int(fator_pad * max(0.11 * min(bw, bh), 0.45 * estilo["medidas"]["alt_tinta"])))
    sub = (util[by1:by2, bx1:bx2] > 0).astype(np.uint8)
    dist = cv2.distanceTransform(np.pad(sub, 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    inner = dist >= pad
    if not inner.any():
        inner = dist >= max(1, pad // 3)
    iy, ix = np.nonzero(inner)
    cx = int(np.median(ix))
    cy = float((iy.min() + iy.max()) / 2)
    if centro is not None:
        # o letrista já centralizou o texto original no balão: usa o mesmo centro
        # (resolve balões encostados/aninhados, onde a área livre engana)
        cx = int(np.clip(round(centro[0] - bx1), ix.min(), ix.max()))
        cy = float(np.clip(centro[1] - by1, iy.min(), iy.max()))

    nome = estilo["fonte"]
    chave = "alta" if estilo["caixa_alta"] else "mista"
    p100 = fontes.perfis()[nome][chave]
    med = estilo["medidas"]
    s0 = max(10, int(round(100 * med["alt_tinta"] / max(1.0, p100["alt_tinta"]))))
    # espaçamento: diferença entre largura por letra do original e da fonte
    track_rel = float(np.clip(0.5 * (med["larg_rel"] - p100["larg_rel"]), -0.06, 0.06))
    k = float(np.clip(med["incl"] - fontes.INCLINACAO_FONTE.get(nome, 0.0), -0.05, 0.3))
    caminho = fontes.caminho(nome)
    if estilo["caixa_alta"]:
        texto = texto.upper()
    palavras = texto.split()

    for hifen in (False, True):
        opcoes: list[dict] = []
        s = s0
        while s >= max(8, int(s0 * MIN_REL)):
            fonte = ImageFont.truetype(caminho, s)
            ink = med["alt_tinta"] * s / s0
            track = track_rel * ink
            stroke = max(1, round(s * 0.07)) if estilo.get("contorno") else 0
            lh = s * ENTRELINHA
            ws = _hifenizar(palavras, 7) if hifen else palavras
            medir = lambda t: _largura(fonte, t, track, stroke)  # noqa: E731
            for n in range(1, 25):
                bloco = n * lh
                if bloco > (iy.max() - iy.min()) + 1:
                    break
                topo = cy - bloco / 2
                topo = max(float(iy.min()), min(topo, float(iy.max() + 1) - bloco))  # não sai da área
                larguras, spans = [], []
                ok = True
                for i in range(n):
                    y1 = int(topo + i * lh)
                    sp = _spans(inner, y1, int(y1 + lh), cx)
                    if sp is None:
                        ok = False
                        break
                    spans.append(sp)
                    larguras.append(sp[1] - sp[0] - abs(k) * lh)
                if not ok:
                    continue
                linhas = _quebrar_n(ws, larguras, medir)
                if linhas is not None and len(linhas) == n:
                    opcoes.append({"fonte": caminho, "tamanho": s, "track": track, "stroke": stroke,
                                   "linhas": linhas, "spans": spans, "topo": topo, "lh": lh, "k": k,
                                   "cy": cy, "origem": (int(bx1), int(by1)), "caixa": (int(bw), int(bh))})
            if opcoes and s < opcoes[0]["tamanho"] * 0.88:
                break
            s = int(s * 0.94) if s > 20 else s - 1
        if opcoes:
            # entre os tamanhos até 12% menores que o maior possível, prefere o
            # número de linhas mais parecido com o original (mesma "forma" do texto)
            maior = opcoes[0]["tamanho"]
            boas = [o for o in opcoes if o["tamanho"] >= maior * 0.88]
            alvo = n_original or len(boas[0]["linhas"])
            return min(boas, key=lambda o: (abs(len(o["linhas"]) - alvo), -o["tamanho"]))
    return None


def desenhar(img: Image.Image, plano: dict, estilo: dict) -> None:
    """Desenha no lugar (img RGB)."""
    bw, bh = plano["caixa"]
    ox, oy = plano["origem"]
    camada = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    fonte = ImageFont.truetype(plano["fonte"], plano["tamanho"])
    cor = tuple(estilo["cor"]) + (255,)
    contorno = tuple(estilo["contorno"]) + (255,) if estilo.get("contorno") else None
    track, stroke, lh, k, cy = plano["track"], plano["stroke"], plano["lh"], plano["k"], plano["cy"]
    asc, desc = fonte.getmetrics()
    for i, (txt, (l, r)) in enumerate(zip(plano["linhas"], plano["spans"])):
        y_l = plano["topo"] + i * lh
        meio_l = y_l + lh / 2
        tw = _largura(fonte, txt, track, stroke)
        # posição antes do cisalhamento, p/ cair centrada no trecho depois dele
        x = (l + r) / 2 - tw / 2 - k * (cy - meio_l) + stroke
        y = meio_l - (asc + desc) / 2
        for ch in txt:
            d.text((x, y), ch, font=fonte, fill=cor,
                   stroke_width=stroke, stroke_fill=contorno)
            x += fonte.getlength(ch) + track
    if abs(k) > 0.01:
        camada = camada.transform(camada.size, Image.AFFINE, (1, k, -k * cy, 0, 1, 0),
                                  resample=Image.BICUBIC)
    img.paste(camada, (ox, oy), camada)
