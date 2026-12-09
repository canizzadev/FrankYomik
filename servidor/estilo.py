"""Etapa 2c-2: identifica o estilo do texto original para imitar na tradução.

Mede a tinta das letras (cor, contorno, espessura, espaçamento, inclinação,
variação do traço), decide a categoria (fala, pincel, impacto, sistema,
terror) e escolhe no catálogo a fonte livre com medidas mais parecidas.
"""
from __future__ import annotations

import cv2
import numpy as np

import fontes

LIMIAR_PINCEL = 0.30        # variação do traço: só isso já indica pincel
LIMIAR_PINCEL_COR = 0.24    # ...ou um pouco menos, se a letra for colorida (grito)
LIMIAR_IMPACTO = 0.24       # traço muito grosso p/ a altura → letra de impacto


def _mediana(px: np.ndarray) -> list[int]:
    return [int(v) for v in np.median(px, axis=0)] if len(px) else [0, 0, 0]


def analisar(arr: np.ndarray, texto: dict, info: dict, idioma: str = "pt-BR") -> dict:
    letras = info.get("letras")
    cor_fundo = np.array(info["cor_fundo"], np.float32)
    linhas = texto.get("linhas") or [texto["bbox"]]
    h, w = arr.shape[:2]

    # tinta: pixels diferentes do fundo dentro das linhas
    T = np.zeros((h, w), np.uint8)
    for l in linhas:
        x1, y1, x2, y2 = max(0, l[0]), max(0, l[1]), min(w, l[2]), min(h, l[3])
        sub = arr[y1:y2, x1:x2].astype(np.float32)
        T[y1:y2, x1:x2] = (np.linalg.norm(sub - cor_fundo, axis=2) > 60).astype(np.uint8) * 255
    if letras is not None:
        T &= cv2.dilate(letras, np.ones((3, 3), np.uint8))

    n_chars = max(1, len(texto["texto"].replace(" ", "")))
    med = fontes.medir(T, linhas, n_chars)

    # cores: núcleo do traço = preenchimento; borda = contorno (se não for só antialias)
    dist = cv2.distanceTransform((T > 0).astype(np.uint8), cv2.DIST_L2, 3)
    esp = med["esp_rel"] * med["alt_tinta"]
    nucleo = dist >= max(1.0, esp * 0.35)
    borda = (T > 0) & (dist < max(1.0, esp * 0.2))
    preench = _mediana(arr[nucleo])
    anel = _mediana(arr[borda])
    p, a, f = (np.array(x, np.float32) for x in (preench, anel, cor_fundo))
    seg = f - p
    tpar = float(np.clip(np.dot(a - p, seg) / max(1e-6, np.dot(seg, seg)), 0, 1))
    fora_mistura = float(np.linalg.norm(a - (p + tpar * seg)))
    tem_contorno = bool(np.linalg.norm(p - a) > 90 and np.linalg.norm(a - f) > 60 and fora_mistura > 45)

    alfa = [c for c in texto["texto"] if c.isalpha()]
    caixa_alta = bool(alfa) and sum(c.isupper() for c in alfa) / len(alfa) > 0.9
    colorida = (max(preench) - min(preench)) > 80
    vt = med["var_traco"]

    if not caixa_alta:
        cat = "sistema"
    elif vt >= LIMIAR_PINCEL or (vt >= LIMIAR_PINCEL_COR and colorida):
        cat = "pincel"
    elif med["esp_rel"] >= LIMIAR_IMPACTO:
        cat = "impacto"
    else:
        cat = "fala"

    return {
        "categoria": cat,
        "cor": preench,
        "contorno": anel if tem_contorno else None,
        "caixa_alta": caixa_alta,
        "medidas": med,
    }


def analisar_todos(arr: np.ndarray, textos: list[dict], infos: list[dict], idioma: str = "pt-BR") -> list[dict]:
    """Estilo de cada texto + UMA fonte por categoria na tira (leitura consistente).

    A fonte é escolhida pela mediana das medidas de todos os textos da categoria,
    o que também reduz o ruído de balões pequenos.
    """
    estilos = [analisar(arr, t, i, idioma) for t, i in zip(textos, infos)]
    grupos: dict[tuple, list[dict]] = {}
    for e in estilos:
        m = e["medidas"]
        italico = m["incl"] >= 0.12
        negrito = m["esp_rel"] >= 0.165
        e["variante"] = ("italico " if italico else "") + ("negrito" if negrito else "normal")
        grupos.setdefault((e["categoria"], e["caixa_alta"], italico, negrito), []).append(e)
    for (cat, alta, _it, _ng), es in grupos.items():
        med = {k: float(np.median([e["medidas"][k] for e in es])) for k in es[0]["medidas"]}
        fonte, perfil = fontes.escolher(cat, med, alta, idioma)
        for e in es:
            e["fonte"] = fonte
            e["perfil_fonte"] = perfil
    return estilos
