"""Ordem de leitura dos textos (só muda a ordem mandada ao tradutor/contexto).

- Tira de webtoon (bem mais alta que larga): de cima para baixo.
- Página de mangá (altura/largura < ~2.2): quadros achados pelas calhas (faixas
  de fundo liso entre os quadros, corte XY recursivo), quadros em linhas de
  cima para baixo e, dentro da linha, da direita para a esquerda; dentro do
  quadro, os balões também em linhas, da direita para a esquerda.
Cada texto continua com a própria região: só a posição na lista muda.
"""
from __future__ import annotations

import numpy as np
from PIL import Image

LIMIAR_PAGINA = 2.2   # altura/largura abaixo disso = página (não tira)
TOL_COR = 28          # diferença do fundo que ainda conta como calha
CALHA_CHEIA = 0.985   # fração da linha/coluna que precisa ser fundo
MAX_NIVEIS = 6


def eh_pagina(largura: int, altura: int) -> bool:
    return altura / max(1, largura) < LIMIAR_PAGINA


def _faixas(vazio: np.ndarray, min_calha: int, min_conteudo: int) -> list[tuple[int, int]]:
    """Trechos de conteúdo separados por calhas (vazio = True onde é calha)."""
    faixas, ini, n = [], None, len(vazio)
    k = 0
    while k < n:
        if not vazio[k]:
            if ini is None:
                ini = k
            k += 1
            continue
        j = k
        while j < n and vazio[j]:
            j += 1
        if ini is not None and (j - k >= min_calha or j == n):
            faixas.append((ini, k))
            ini = None
        k = j
    if ini is not None:
        faixas.append((ini, n))
    return [f for f in faixas if f[1] - f[0] >= min_conteudo]


def paineis(img: Image.Image) -> list[list[int]]:
    """Caixas dos quadros, já na ordem de leitura de mangá (direita → esquerda)."""
    g = np.asarray(img.convert("L"), dtype=np.int16)
    h, w = g.shape
    borda = np.concatenate([g[:max(1, h // 100)].ravel(), g[-max(1, h // 100):].ravel(),
                            g[:, :max(1, w // 100)].ravel(), g[:, -max(1, w // 100):].ravel()])
    fundo = int(np.median(borda))
    calha = np.abs(g - fundo) <= TOL_COR
    min_calha = max(3, int(0.004 * max(h, w)))
    min_conteudo = max(20, int(0.04 * min(h, w)))

    def corte(x1, y1, x2, y2, horizontal: bool, tentou_outro: bool, nivel: int) -> list[list[int]]:
        sub = calha[y1:y2, x1:x2]
        if sub.size == 0:
            return []
        if horizontal:
            fs = _faixas(sub.mean(axis=1) >= CALHA_CHEIA, min_calha, min_conteudo)
            caixas = [(x1, y1 + a, x2, y1 + b) for a, b in fs]
        else:
            fs = _faixas(sub.mean(axis=0) >= CALHA_CHEIA, min_calha, min_conteudo)
            caixas = [(x1 + a, y1, x1 + b, y2) for a, b in reversed(fs)]  # direita → esquerda
        if len(caixas) > 1 and nivel < MAX_NIVEIS:
            out = []
            for c in caixas:
                out += corte(*c, not horizontal, False, nivel + 1)
            return out
        if not tentou_outro and nivel < MAX_NIVEIS:
            c = caixas[0] if caixas else (x1, y1, x2, y2)
            return corte(*c, not horizontal, True, nivel + 1)
        return [[x1, y1, x2, y2]]

    return corte(0, 0, w, h, True, False, 0)


def _linhas_rtl(itens: list[tuple[int, list[int]]]) -> list[int]:
    """Agrupa caixas em linhas (sobreposição vertical) e lê cada linha da direita p/ a esquerda."""
    linhas: list[list[tuple[int, list[int]]]] = []
    for k, b in sorted(itens, key=lambda t: (t[1][1], -t[1][2])):
        alvo = None
        for ln in linhas:
            y1 = min(c[1] for _, c in ln)
            y2 = max(c[3] for _, c in ln)
            sobre = min(y2, b[3]) - max(y1, b[1])
            if sobre >= 0.5 * min(b[3] - b[1], y2 - y1):
                alvo = ln
                break
        if alvo is None:
            linhas.append([(k, b)])
        else:
            alvo.append((k, b))
    out = []
    for ln in linhas:
        out += [k for k, _ in sorted(ln, key=lambda t: -(t[1][0] + t[1][2]))]
    return out


def ordenar(textos: list[dict], img: Image.Image) -> list[dict]:
    """Reordena a lista de textos (cada um com sua bbox) na ordem de leitura."""
    w, h = img.size
    textos = sorted(textos, key=lambda t: (t["bbox"][1], t["bbox"][0]))
    if len(textos) < 2 or not eh_pagina(w, h):
        return textos
    try:
        quadros = paineis(img)
    except Exception:
        quadros = [[0, 0, w, h]]
    por_quadro: dict[int, list[tuple[int, list[int]]]] = {}
    for k, t in enumerate(textos):
        b = t["bbox"]
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        dentro = [q for q, c in enumerate(quadros) if c[0] <= cx <= c[2] and c[1] <= cy <= c[3]]
        if dentro:
            q = dentro[0]
        else:  # centro caiu na calha: quadro mais perto
            q = min(range(len(quadros)), key=lambda q: np.hypot(
                max(quadros[q][0] - cx, 0, cx - quadros[q][2]), max(quadros[q][1] - cy, 0, cy - quadros[q][3])))
        por_quadro.setdefault(q, []).append((k, b))
    ordem = []
    for q in sorted(por_quadro):
        ordem += _linhas_rtl(por_quadro[q])
    return [textos[k] for k in ordem]
