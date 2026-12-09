"""Etapa 2c-1: apaga o texto original e calcula a área útil de cada balão.

Para cada região de texto:
1. Mede a cor de fundo num anel em volta do texto (dentro do balão).
2. Área útil = interior do balão com essa cor (buracos das letras preenchidos).
   É onde a tradução pode ser escrita depois (2c-3).
3. Apaga as letras:
   - fundo liso/degradê → OpenCV inpaint (rápido, perfeito em cor sólida);
   - fundo com textura/arte → LaMa (IA), só nas linhas de texto.
"""
from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np
import torch

LAMA = Path(__file__).resolve().parent.parent / "modelos" / "big-lama.pt"
LIMIAR_LISO = 14.0  # desvio padrão do anel abaixo disso = fundo liso

_lama = None
_lama_dev = None
_lock = threading.Lock()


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


def _carregar_lama():
    global _lama, _lama_dev
    with _lock:
        if _lama is None:
            modelo = torch.jit.load(str(LAMA), map_location="cpu").eval()
            _lama_dev = "cpu"
            if torch.backends.mps.is_available():
                try:
                    m2 = modelo.to("mps")
                    x = torch.zeros(1, 3, 64, 64, device="mps")
                    m2(x, torch.zeros(1, 1, 64, 64, device="mps"))
                    modelo, _lama_dev = m2, "mps"
                except Exception:
                    modelo = modelo.to("cpu")
            _lama = modelo
    return _lama, _lama_dev


def _lama_inpaint(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    modelo, dev = _carregar_lama()
    h, w = mask.shape
    ph, pw = (8 - h % 8) % 8, (8 - w % 8) % 8
    img = np.pad(rgb, ((0, ph), (0, pw), (0, 0)), mode="reflect")
    msk = np.pad(mask, ((0, ph), (0, pw)), mode="reflect")
    ti = torch.from_numpy(img).permute(2, 0, 1)[None].float().div(255).to(dev)
    tm = (torch.from_numpy(msk)[None, None].float() > 127).float().to(dev)
    with torch.no_grad():
        out = modelo(ti, tm)[0].permute(1, 2, 0).cpu().numpy()
    out = np.clip(out * 255, 0, 255).astype(np.uint8)[:h, :w]
    return np.where(mask[..., None] > 127, out, rgb)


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
        if liso and not vaza:
            limpo = cv2.inpaint(crop, mcrop, 5, cv2.INPAINT_TELEA)
            metodo = "opencv"
        else:
            limpo = _lama_inpaint(crop, mcrop)
            metodo = "lama"
        # dupla checagem: sobrou sombra/fantasma da letra? (barato; só refaz se precisar)
        alt = float(np.median([l[3] - l[1] for l in (t.get("linhas") or [t["bbox"]])]))
        mcrop2 = _residuo(limpo, mcrop, cor, liso, var, alt,
                          util[c[1]:c[3], c[0]:c[2]] if util is not None else None)
        if mcrop2 is not None:
            if liso and not vaza:
                limpo = cv2.inpaint(crop, mcrop2, 5, cv2.INPAINT_TELEA)
            else:
                limpo = _lama_inpaint(crop, mcrop2)
            metodo += "+2"  # a máscara original segue p/ a análise de estilo
        out[c[1]:c[3], c[0]:c[2]] = limpo
        if util is None:
            util = area_util_forma(out, t["bbox"], t.get("balao"), cor)
        infos.append({"metodo": metodo, "liso": liso, "cor_fundo": [round(v) for v in cor.tolist()],
                      "var": round(var, 1), "util": util, "letras": letras})
    return out, infos
