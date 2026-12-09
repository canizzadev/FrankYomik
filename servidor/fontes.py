"""Catálogo de fontes livres + escolha da mais parecida com o original.

Cada fonte é desenhada uma vez e medida com as MESMAS métricas usadas no
texto original (espessura, largura por letra, inclinação, variação do traço).
Na hora de traduzir, escolhe a fonte da categoria com medidas mais próximas.
Perfis ficam em cache em fontes/perfis.json.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

PASTA = Path(__file__).resolve().parent / "fontes"
CACHE = PASTA / "perfis.json"

# catálogo editável: fontes/catalogo.json (categoria → nomes de arquivo sem extensão)
_CAT = json.loads((PASTA / "catalogo.json").read_text())
CATEGORIAS: dict[str, list[str]] = _CAT["categorias"]
# inclinação própria de cada fonte (a medida automática erra em letra de mão)
INCLINACAO_FONTE: dict[str, float] = _CAT.get("inclinacao", {})
AMOSTRA_ALTA = "THE BROWN FOX HAD WILD MAKERS"  # sem letras que descem (Q, J)
AMOSTRA_MISTA = "The brown fox had wild makers"
# caracteres que a fonte precisa ter p/ cada idioma (latinos; CJK usa outra fonte)
CHARS_IDIOMA = {"pt-BR": "ãõçáéíóúâêôàÃÕÇÁÉÍÓÚÂÊÔÀ", "es": "ñáéíóúüÑ¿¡", "fr": "éèêàçùœ", "de": "äöüßÄÖÜ"}


def medir(mask: np.ndarray, linhas: list[list[int]], n_chars: int) -> dict:
    """Métricas da tinta (mask uint8 0/255), relativas à altura da tinta."""
    h, w = mask.shape
    alts, largs = [], []
    for l in linhas:
        x1, y1, x2, y2 = max(0, l[0]), max(0, l[1]), min(w, l[2]), min(h, l[3])
        sub = mask[y1:y2, x1:x2] > 0
        if not sub.any():
            continue
        ys = np.nonzero(sub.any(axis=1))[0]
        xs = np.nonzero(sub.any(axis=0))[0]
        alts.append(ys[-1] - ys[0] + 1)
        largs.append(xs[-1] - xs[0] + 1)
    alt = float(np.median(alts)) if alts else 1.0
    m = (mask > 0).astype(np.uint8)
    dist = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    esp = float(np.percentile(dist[dist > 0], 90)) * 2 if (dist > 0).any() else 1.0
    crista = (dist > 0) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3) & (dist >= 1.5)
    vals = dist[crista]
    var_traco = float(vals.std() / vals.mean()) if len(vals) > 10 else 0.0
    caixas = [l for l in linhas]
    if caixas:
        bx1 = max(0, min(l[0] for l in caixas)); by1 = max(0, min(l[1] for l in caixas))
        bx2 = min(w, max(l[2] for l in caixas)); by2 = min(h, max(l[3] for l in caixas))
        recorte = m[by1:by2, bx1:bx2] * 255
    else:
        recorte = m * 255
    return {
        "alt_tinta": round(alt, 1),
        "esp_rel": round(esp / alt, 3),
        "larg_rel": round(sum(largs) / max(1, n_chars) / alt, 3),
        "var_traco": round(var_traco, 3),
        "incl": inclinacao(recorte.astype(np.uint8)),
    }


def inclinacao(mask: np.ndarray) -> float:
    """Inclinação (dx/dy) que deixa as hastes mais verticais. >0 = itálico."""
    h, w = mask.shape
    if h < 8 or w < 8:
        return 0.0
    melhor, melhor_s = 0.0, -1.0
    for s in np.linspace(-0.4, 0.4, 33):
        M = np.float32([[1, s, -s * h / 2], [0, 1, 0]])
        col = cv2.warpAffine(mask, M, (w, h)).sum(axis=0).astype(np.float64)
        nit = float((col ** 2).sum())
        if nit > melhor_s:
            melhor, melhor_s = float(s), nit
    return round(melhor, 2)


def _perfil(nome: str, tamanho: int = 100) -> dict:
    arq = caminho(nome)
    fonte = ImageFont.truetype(arq, tamanho)
    out = {}
    for chave, txt in (("alta", AMOSTRA_ALTA), ("mista", AMOSTRA_MISTA)):
        img = Image.new("L", (tamanho * 30, tamanho * 3), 0)
        ImageDraw.Draw(img).text((tamanho // 2, tamanho // 2), txt, font=fonte, fill=255)
        arr = np.array(img)
        arr = (arr > 127).astype(np.uint8) * 255
        ys, xs = np.nonzero(arr)
        caixa = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        out[chave] = medir(arr, [caixa], len(txt.replace(" ", "")))
    if tamanho != 100:
        return out
    cmap = TTFont(arq).getBestCmap() or {}
    out["idiomas"] = [i for i, cs in CHARS_IDIOMA.items() if all(ord(c) in cmap for c in cs)]
    return out


@lru_cache(maxsize=1)
def perfis() -> dict:
    nomes = [n for ns in CATEGORIAS.values() for n in ns]
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    if set(nomes) - set(cache):
        for n in nomes:
            if n not in cache:
                cache[n] = _perfil(n)
        CACHE.write_text(json.dumps(cache, indent=1))
    return cache


def escolher(categoria: str, medidas: dict, caixa_alta: bool, idioma: str = "pt-BR") -> tuple[str, dict]:
    """Fonte da categoria mais parecida com as medidas do original."""
    ps = perfis()
    chave = "alta" if caixa_alta else "mista"
    cands = [n for n in CATEGORIAS.get(categoria, CATEGORIAS["fala"])
             if idioma not in CHARS_IDIOMA or idioma in ps[n]["idiomas"]] or CATEGORIAS["fala"][:1]

    # mede cada candidata no mesmo tamanho de letra do original (métricas dependem da escala)
    alvo = medidas["alt_tinta"]

    def no_tamanho(n):
        t = max(8, int(round(100 * alvo / max(1.0, ps[n][chave]["alt_tinta"]))))
        return _perfil_cache(n, t)[chave]

    def dist(n):
        p = no_tamanho(n)
        return (3 * abs(p["esp_rel"] - medidas["esp_rel"]) / 0.05
                + 2 * abs(p["larg_rel"] - medidas["larg_rel"]) / 0.1
                + 2 * abs(p["var_traco"] - medidas["var_traco"]) / 0.05
                + 1.5 * abs(INCLINACAO_FONTE.get(n, 0.0) - medidas["incl"]) / 0.1)

    melhor = min(cands, key=dist)
    return melhor, no_tamanho(melhor)


@lru_cache(maxsize=4096)
def _perfil_cache(nome: str, tamanho: int) -> dict:
    return _perfil(nome, tamanho)


def caminho(nome: str) -> str:
    for ext in (".ttf", ".otf", ".TTF", ".OTF"):
        if (PASTA / f"{nome}{ext}").exists():
            return str(PASTA / f"{nome}{ext}")
    raise FileNotFoundError(nome)
