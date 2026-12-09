"""Etapa 2c-1: apaga o texto original e calcula a área útil de cada balão.

Para cada região de texto:
1. Mede a cor de fundo num anel em volta do texto (dentro do balão).
2. Área útil = interior do balão com essa cor (buracos das letras preenchidos).
   É onde a tradução pode ser escrita depois (2c-3).
3. Apaga as letras:
   - fundo liso/degradê → OpenCV inpaint (rápido, perfeito em cor sólida);
   - fundo com textura/arte → LaMa (IA), só nas linhas de texto.
4. Depois do LaMa: corrige o desvio suave de tom (medido nos pixels lisos em volta)
   e cola o resultado só nas letras (dilatadas), com borda suavizada.

Créditos: ajuste de tom, composição só nas letras e supressão de ringing de JPEG
adaptados de MangaTranslator (Apache-2.0); modelo LaMa Manga = mayocream/lama-manga (MIT).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import cv2
import numpy as np
import torch

from lama_manga import LamaGerador, carregar as _carregar_manga

MODELOS = Path(__file__).resolve().parent.parent / "modelos"
LAMA = MODELOS / "big-lama.pt"          # LaMa genérico (TorchScript), mantido p/ voltar
LAMA_MANGA = MODELOS / "lama-manga"     # config.json + lama-manga.safetensors
# Qual LaMa usar: "manga" (padrão, ajustado p/ mangá) ou "big" (genérico antigo).
# Para voltar: MANGA_LAMA=big no ambiente do servidor, ou troque o padrão aqui.
LAMA_MODELO = os.environ.get("MANGA_LAMA", "manga").strip().lower()
# Ajuste de tom + composição suave depois do LaMa (MANGA_AJUSTE_TOM=0 desliga)
AJUSTE_TOM = os.environ.get("MANGA_AJUSTE_TOM", "1") != "0"
LIMIAR_LISO = 14.0  # desvio padrão do anel abaixo disso = fundo liso

# Ajuste de tom (valores de MangaTranslator, core/image/glyph_mask.py)
TOM_JANELA_LISA = 7      # janela p/ decidir se o pixel é "liso"
TOM_FAIXA_LISA = 12      # variação máxima (níveis) dentro da janela
TOM_TOLERANCIA = 24      # só amostra onde LaMa e original já quase concordam
TOM_MIN_AMOSTRAS = 16

_lama = None
_lama_dev = None
_lama_mult = 8
_lock = threading.Lock()
_lock_inferencia = threading.Lock()  # uma inferência por vez no MPS


def _clip(b, w, h):
    return [max(0, int(b[0])), max(0, int(b[1])), min(w, int(b[2])), min(h, int(b[3]))]


def _expandir(b, px):
    return [b[0] - px, b[1] - px, b[2] + px, b[3] + px]


def analisar_fundo(arr: np.ndarray, bbox_txt, bbox_limite) -> tuple[np.ndarray, float]:
    """Cor mediana e variação do anel em volta do texto."""
    h, w = arr.shape[:2]
    alt = bbox_txt[3] - bbox_txt[1]
    e = max(6, int(alt * 0.12))
    fora = _clip(_expandir(bbox_txt, e), w, h)
    if bbox_limite:
        fora = _clip([max(fora[0], bbox_limite[0]), max(fora[1], bbox_limite[1]),
                      min(fora[2], bbox_limite[2]), min(fora[3], bbox_limite[3])], w, h)
    reg = arr[fora[1]:fora[3], fora[0]:fora[2]].reshape(-1, 3).astype(np.float32)
    m = np.ones((fora[3] - fora[1], fora[2] - fora[0]), bool)
    tx = _clip(bbox_txt, w, h)
    m[max(0, tx[1] - fora[1]):max(0, tx[3] - fora[1]), max(0, tx[0] - fora[0]):max(0, tx[2] - fora[0])] = False
    anel = reg[m.reshape(-1)]
    if len(anel) < 20:
        anel = reg
    cor = np.median(anel, axis=0)
    # variação robusta: distância mediana à cor de fundo
    var = float(np.percentile(np.linalg.norm(anel - cor, axis=1), 75))
    return cor, var


def _distancia(arr, cor):
    return np.linalg.norm(arr.astype(np.float32) - cor[None, None, :], axis=2)


def _area_solta(bbox_txt, w, h) -> np.ndarray:
    """Texto fora de balão: a tradução pode ocupar um pouco mais que o inglês."""
    bw, bh = bbox_txt[2] - bbox_txt[0], bbox_txt[3] - bbox_txt[1]
    b = _clip([bbox_txt[0] - int(bw * 0.15), bbox_txt[1] - int(bh * 0.30),
               bbox_txt[2] + int(bw * 0.15), bbox_txt[3] + int(bh * 0.30)], w, h)
    mask = np.zeros((h, w), np.uint8)
    mask[b[1]:b[3], b[0]:b[2]] = 255
    return mask


def area_util(arr: np.ndarray, bbox_txt, bbox_balao, cor) -> np.ndarray:
    """Máscara (tamanho da imagem) do interior do balão onde cabe texto."""
    h, w = arr.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    if not bbox_balao:
        return _area_solta(bbox_txt, w, h)
    b = _clip(bbox_balao, w, h)
    sub = arr[b[1]:b[3], b[0]:b[2]]
    parecido = (_distancia(sub, cor) < 40).astype(np.uint8) * 255
    # sem "fechamento" morfológico: ele apagava contornos finos do balão e a área
    # vazava p/ fora. Buracos das letras são preenchidos depois pelo contorno externo.
    fechado = cv2.morphologyEx(parecido, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    # pega o componente que contém o texto
    n, rot, stats, _ = cv2.connectedComponentsWithStats(fechado, 8)
    t = [bbox_txt[0] - b[0], bbox_txt[1] - b[1], bbox_txt[2] - b[0], bbox_txt[3] - b[1]]
    # componente com mais pixels DENTRO da caixa do texto = interior do balão
    # (a região de fora também "envolve" o texto pela caixa, mas não tem pixels lá dentro)
    sub_rot = rot[max(0, t[1]):max(0, t[3]), max(0, t[0]):max(0, t[2])]
    cont_rot = np.bincount(sub_rot.ravel(), minlength=n)
    cont_rot[0] = 0
    melhor = int(cont_rot.argmax()) if cont_rot.max() > 0 else 0
    # se esse componente encosta em 3+ bordas da caixa do balão, é o fundo de fora
    if melhor:
        x, y, ww, hh, _a = stats[melhor]
        bordas = (x <= 1) + (y <= 1) + (x + ww >= rot.shape[1] - 1) + (y + hh >= rot.shape[0] - 1)
        if bordas >= 3 and _a > 0.9 * rot.size:
            melhor = 0
    if melhor == 0:
        mask[max(0, bbox_txt[1]):bbox_txt[3], max(0, bbox_txt[0]):bbox_txt[2]] = 255
        return mask
    comp = (rot == melhor).astype(np.uint8) * 255
    # preenche buracos internos (letras)
    cont, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cheio = np.zeros_like(comp)
    cv2.drawContours(cheio, cont, -1, 255, cv2.FILLED)
    mask[b[1]:b[3], b[0]:b[2]] = cheio
    # garante que a região do texto original está incluída
    tx = _clip(bbox_txt, w, h)
    mask[tx[1]:tx[3], tx[0]:tx[2]] = 255
    return mask


def area_util_forma(arr: np.ndarray, bbox_txt, bbox_balao, cor) -> np.ndarray:
    """Balão com textura: usa a forma geométrica do balão.

    Cantos internos da caixa com a cor de fundo → balão retangular (janela de
    sistema); senão → elipse inscrita (balão redondo).
    """
    h, w = arr.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    tx = _clip(bbox_txt, w, h)
    if not bbox_balao:
        return _area_solta(bbox_txt, w, h)
    b = _clip(bbox_balao, w, h)
    bw, bh = b[2] - b[0], b[3] - b[1]
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2

    def alcance(dx, dy):
        """Fração do caminho centro→borda da caixa ainda com cor de fundo."""
        passos = 200
        fora = 0
        for i in range(passos):
            f = i / passos
            x = int(cx + dx * f * bw / 2)
            y = int(cy + dy * f * bh / 2)
            if not (0 <= x < w and 0 <= y < h):
                return f
            if np.linalg.norm(arr[y, x].astype(np.float32) - cor) > 60:
                fora += 1
                if fora >= 4:
                    return max(0.0, f - 3 / passos)
            else:
                fora = 0
        return 1.0

    cantos = np.median([alcance(sx, sy) for sx in (-1, 1) for sy in (-1, 1)])
    lados = np.median([alcance(1, 0), alcance(-1, 0), alcance(0, 1), alcance(0, -1)])
    if lados > 0.4 and cantos / lados > 0.85:  # retângulo
        r = min(cantos, lados) * 0.92
        mx, my = int(bw / 2 * r), int(bh / 2 * r)
        mask[int(cy) - my:int(cy) + my, int(cx) - mx:int(cx) + mx] = 255
    else:  # elipse
        r = lados * 0.92 if lados > 0.4 else 0.9
        cv2.ellipse(mask, (int(cx), int(cy)), (int(bw / 2 * r), int(bh / 2 * r)),
                    0, 0, 360, 255, cv2.FILLED)
    return mask


def mascara_letras(arr, linhas, bbox_txt, cor, liso: bool, util: np.ndarray | None,
                   var: float = 0.0) -> np.ndarray:
    """Máscara das letras a apagar.

    Região = caixa do detector + linhas do OCR, com folga. Dentro dela, "tinta" =
    pixels que destoam do fundo. Componentes de tinta que encostam na borda da
    região são o contorno do balão ou traços do desenho atravessando → ficam.
    NÃO corta pela área útil do balão: texto que vaza do balão também é apagado.
    """
    h, w = arr.shape[:2]
    m = np.zeros((h, w), np.uint8)
    alts = [l[3] - l[1] for l in (linhas or [])] or [bbox_txt[3] - bbox_txt[1]]
    alt = float(np.median(alts))
    folga = max(6, int(alt * 0.35))
    caixas = [bbox_txt] + list(linhas or [])
    R = _clip(_expandir([min(c[0] for c in caixas), min(c[1] for c in caixas),
                         max(c[2] for c in caixas), max(c[3] for c in caixas)], folga), w, h)
    sub = arr[R[1]:R[3], R[0]:R[2]]
    limiar = 35.0 if liso else float(np.clip(1.5 * var, 50.0, 110.0))
    tinta = (_distancia(sub, cor) > limiar).astype(np.uint8)
    n, rot, stats, _ = cv2.connectedComponentsWithStats(tinta, 8)
    hh, ww = tinta.shape
    for i in range(1, n):
        x, y, cw, ch, _a = stats[i]
        if x <= 0 or y <= 0 or x + cw >= ww or y + ch >= hh:
            tinta[rot == i] = 0  # encosta na borda: contorno/desenho, não letra
    # crescimento por histerese: sombra, brilho e serrilhado em volta das letras são
    # "tinta fraca" — só entram se estiverem colados numa letra (senão sobra fantasma)
    if tinta.any():
        fraco = (_distancia(sub, cor) > (14.0 if liso else max(22.0, 0.55 * limiar))).astype(np.uint8)
        r = max(2, int(alt * 0.22))
        perto = cv2.dilate(tinta, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        if liso and util is not None:
            perto &= (util[R[1]:R[3], R[0]:R[2]] > 0).astype(np.uint8)
        tinta = tinta | (fraco & perto)
    k = max(2, int(alt * (0.06 if liso else 0.10)))
    tinta = cv2.dilate(tinta * 255, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))
    if not liso and tinta.mean() / 255 > 0.85:  # textura forte demais: apaga a região toda
        tinta[:] = 255
    # segurança: o OCR achou texto mas quase nada virou "tinta" → apaga as linhas inteiras
    area_linhas = sum(max(0, (l[2] - l[0]) * (l[3] - l[1])) for l in (linhas or [bbox_txt]))
    if (tinta > 0).sum() < 0.15 * area_linhas:
        for lb in (linhas or [bbox_txt]):
            b = _clip(_expandir(lb, max(3, int(alt * 0.25))), w, h)
            tinta[max(0, b[1] - R[1]):max(0, b[3] - R[1]), max(0, b[0] - R[0]):max(0, b[2] - R[0])] = 255
    m[R[1]:R[3], R[0]:R[2]] = tinta
    return m


def _residuo(limpo, mcrop, cor, liso, var, alt, ucrop):
    """Confere a limpeza. Retorna máscara maior para 2ª passada, ou None se ficou limpo.

    Fundo liso: pixels perto das letras que ainda destoam da cor do balão.
    Fundo com textura: a mancha onde estavam as letras ficou com cor média diferente
    do entorno (fantasma borrado da letra/sombra).
    """
    r = max(3, int(alt * 0.3))
    el = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    zona = cv2.dilate(mcrop, el) > 0
    if liso:
        if ucrop is not None:
            zona &= ucrop > 0
        res = zona & (_distancia(limpo, cor) > 10)
        if res.sum() < max(4, 0.0005 * zona.sum()):
            return None
        extra = cv2.dilate(res.astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
        return np.maximum(mcrop, extra)
    anel = (cv2.dilate(zona.astype(np.uint8), el) > 0) & ~zona
    if anel.sum() < 50 or zona.sum() < 50:
        return None
    dentro = limpo[mcrop > 0].astype(np.float32).mean(0)
    fora = limpo[anel].astype(np.float32).mean(0)
    if np.linalg.norm(dentro - fora) <= max(8.0, 0.3 * var):
        return None
    k = max(3, int(alt * 0.15))
    return cv2.dilate(mcrop, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1)))


def _carregar_big_lama() -> LamaGerador:
    """Pesos do big-lama genérico (TorchScript) no mesmo gerador PyTorch."""
    ts = torch.jit.load(str(LAMA), map_location="cpu")
    p = "model.generator."
    estado = {k[len(p):]: v for k, v in ts.state_dict().items() if k.startswith(p)}
    modelo = LamaGerador()
    modelo.load_state_dict(estado, strict=True)
    return modelo.float().eval()


def _carregar_lama():
    """Carrega o LaMa uma vez só (thread-safe). Retorna (modelo, device)."""
    global _lama, _lama_dev, _lama_mult
    with _lock:
        if _lama is None:
            if LAMA_MODELO != "big" and (LAMA_MANGA / "lama-manga.safetensors").exists():
                modelo, _lama_mult = _carregar_manga(LAMA_MANGA)
            else:
                modelo, _lama_mult = _carregar_big_lama(), 8
            _lama_dev = "cpu"
            if torch.backends.mps.is_available():
                try:
                    m2 = modelo.to("mps")
                    with torch.no_grad():
                        m2(torch.zeros(1, 3, 64, 64, device="mps"), torch.zeros(1, 1, 64, 64, device="mps"))
                    modelo, _lama_dev = m2, "mps"
                except Exception:
                    modelo = modelo.to("cpu")
            _lama = modelo
    return _lama, _lama_dev


def _plano(img: np.ndarray, janela: int, faixa: int) -> np.ndarray:
    """Pixels lisos: variação (máx - mín) na janela abaixo de `faixa` em todo canal."""
    k = np.ones((janela, janela), np.uint8)
    return (cv2.dilate(img, k) - cv2.erode(img, k)).reshape(img.shape[0], img.shape[1], -1).max(2) < faixa


def _suprimir_ringing(rgb: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Troca o ringing fraco de JPEG/WebP colado na máscara pelo tom liso local.

    O LaMa amplifica esses halos (2-3 níveis fora do papel) e desenha traços
    escuros no buraco. Só mexe em pixels de baixo contraste perto de vizinhança
    lisa, e só na ENTRADA do modelo (fora da máscara o original volta intacto).
    Adaptado de MangaTranslator (Apache-2.0), _suppress_lama_boundary_ringing.
    """
    mu = m.astype(np.uint8)
    banda = (cv2.dilate(mu, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) > 0) & ~m
    if not banda.any():
        return rgb
    longe = cv2.dilate(mu, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) == 0
    ref = (longe & _plano(rgb, 5, 7)).astype(np.float32)
    if ref.sum() < 16:
        return rgb
    dens = cv2.GaussianBlur(ref, (0, 0), 8.0)
    cor = cv2.GaussianBlur(rgb.astype(np.float32) * ref[..., None], (0, 0), 8.0) / np.maximum(dens, 1e-6)[..., None]
    trocar = banda & (dens >= 0.25) & (np.abs(rgb.astype(np.float32) - cor).max(2) <= 12.0)
    if not trocar.any():
        return rgb
    out = rgb.copy()
    out[trocar] = np.clip(np.rint(cor[trocar]), 0, 255).astype(np.uint8)
    return out


def _ajustar_tom(antes: np.ndarray, depois: np.ndarray, amostras: np.ndarray, sigma: float) -> np.ndarray:
    """`depois` (saída crua do LaMa, float) deslocado pelo desvio suave antes-depois.

    O LaMa redesenha o papel/fundo alguns níveis fora do tom e levemente borrado;
    colado só nas letras isso vira "mancha" onde estava o texto. O desvio é medido
    só em pixels lisos (nos dois) fora da máscara onde o LaMa quase concorda com o
    original, suavizado por uma gaussiana; longe das amostras cai no desvio global.
    Adaptado de MangaTranslator (Apache-2.0), _match_tone.
    """
    plano = amostras & _plano(antes, TOM_JANELA_LISA, TOM_FAIXA_LISA) \
        & _plano(np.clip(depois, 0, 255).astype(np.uint8), TOM_JANELA_LISA, TOM_FAIXA_LISA)
    dif = antes.astype(np.float32) - depois
    peso = (plano & (np.abs(dif).max(2) < TOM_TOLERANCIA)).astype(np.float32)
    if peso.sum() < TOM_MIN_AMOSTRAS:
        return depois
    glob = (dif * peso[..., None]).sum((0, 1)) / peso.sum()
    dens = cv2.GaussianBlur(peso, (0, 0), sigma)
    local = cv2.GaussianBlur(dif * peso[..., None], (0, 0), sigma) / np.maximum(dens, 1e-6)[..., None]
    confia = np.clip(dens / 0.05, 0.0, 1.0)[..., None]
    return depois + confia * local + (1 - confia) * glob


def _lama_inpaint(rgb: np.ndarray, mask: np.ndarray, alt: float | None = None) -> np.ndarray:
    """Apaga `mask` (>127) com o LaMa. Fora da máscara devolve o original intacto.

    Com AJUSTE_TOM: corrige o tom da saída crua e cola só na máscara (letras
    dilatadas) com a borda interna suavizada, como composite_glyphs do
    MangaTranslator (Apache-2.0). `alt` = altura da letra (escala do ajuste).
    """
    modelo, dev = _carregar_lama()
    m = mask > 127
    h, w = m.shape
    entrada = _suprimir_ringing(rgb, m) if AJUSTE_TOM else rgb
    mult = _lama_mult
    ph, pw = (-h) % mult, (-w) % mult
    modo = "reflect" if h > ph and w > pw else "edge"
    img = np.pad(entrada, ((0, ph), (0, pw), (0, 0)), mode=modo)
    msk = np.pad(m, ((0, ph), (0, pw)), mode=modo)
    ti = torch.from_numpy(img).permute(2, 0, 1)[None].float().div(255).to(dev)
    tm = torch.from_numpy(msk)[None, None].float().to(dev)
    with torch.no_grad(), _lock_inferencia:
        cru = modelo(ti, tm)[0].permute(1, 2, 0).float().cpu().numpy()
    cru = cru[:h, :w] * 255.0
    if not AJUSTE_TOM:
        return np.where(m[..., None], np.clip(cru, 0, 255).round().astype(np.uint8), rgb)
    a = alt if alt else 20.0
    raio = max(2, int(a * 0.10))  # mesma escala da dilatação das letras
    # amostra fora da máscara, com folga de 2 px (halo/serrilhado da letra)
    longe = cv2.dilate(m.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))) == 0
    novo = _ajustar_tom(rgb, cru, longe, 3.0 * raio)
    # borda interna suave: alfa sobe de 0 a 1 ao longo de meia dilatação p/ dentro
    pena = max(1, raio // 2)
    dist = cv2.distanceTransform(m.astype(np.uint8), cv2.DIST_L2, 3)
    alfa = np.clip(dist / pena, 0.0, 1.0)[..., None]
    out = novo * alfa + rgb.astype(np.float32) * (1 - alfa)
    return np.where(m[..., None], np.clip(out, 0, 255).round(), rgb).astype(np.uint8)


def limpar(arr: np.ndarray, textos: list[dict]) -> tuple[np.ndarray, list[dict]]:
    """Apaga todos os textos. Retorna (imagem limpa, info por texto)."""
    out = arr.copy()
    h, w = arr.shape[:2]
    infos = []
    for t in textos:
        cor, var = analisar_fundo(arr, t["bbox"], t.get("balao"))
        liso = var < LIMIAR_LISO
        if liso:
            util = area_util(arr, t["bbox"], t.get("balao"), cor)
        else:
            util = None  # medida depois da limpeza (sem letras no caminho)
        letras = mascara_letras(arr, t.get("linhas"), t["bbox"], cor, liso, util, var)
        ys, xs = np.nonzero(letras)
        if len(xs) == 0:
            util = util if util is not None else area_util_forma(out, t["bbox"], t.get("balao"), cor)
            infos.append({"metodo": "nada", "liso": liso, "cor_fundo": cor.tolist(), "var": var, "util": util})
            continue
        pad = 48
        c = _clip([xs.min() - pad, ys.min() - pad, xs.max() + pad, ys.max() + pad], w, h)
        crop = out[c[1]:c[3], c[0]:c[2]]
        mcrop = letras[c[1]:c[3], c[0]:c[2]]
        # parte da máscara fora do balão liso (texto vazando sobre o desenho) → IA
        vaza = False
        if liso and util is not None:
            fora = (mcrop > 0) & (cv2.dilate(util[c[1]:c[3], c[0]:c[2]], np.ones((5, 5), np.uint8)) == 0)
            vaza = fora.sum() > 0.03 * max(1, (mcrop > 0).sum())
        alt = float(np.median([l[3] - l[1] for l in (t.get("linhas") or [t["bbox"]])]))
        if liso and not vaza:
            limpo = cv2.inpaint(crop, mcrop, 5, cv2.INPAINT_TELEA)
            metodo = "opencv"
        else:
            limpo = _lama_inpaint(crop, mcrop, alt)
            metodo = "lama"
        # dupla checagem: sobrou sombra/fantasma da letra? (barato; só refaz se precisar)
        # (com AJUSTE_TOM o resultado já vem com tom corrigido → menos 2ª passadas à toa)
        mcrop2 = _residuo(limpo, mcrop, cor, liso, var, alt,
                          util[c[1]:c[3], c[0]:c[2]] if util is not None else None)
        if mcrop2 is not None:
            if liso and not vaza:
                limpo = cv2.inpaint(crop, mcrop2, 5, cv2.INPAINT_TELEA)
            else:
                limpo = _lama_inpaint(crop, mcrop2, alt)
            metodo += "+2"  # a máscara original segue p/ a análise de estilo
        out[c[1]:c[3], c[0]:c[2]] = limpo
        if util is None:
            util = area_util_forma(out, t["bbox"], t.get("balao"), cor)
        infos.append({"metodo": metodo, "liso": liso, "cor_fundo": [round(v) for v in cor.tolist()],
                      "var": round(var, 1), "util": util, "letras": letras})
    return out, infos
