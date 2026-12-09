"""Teste da etapa 2c-1: apaga o texto original.

Uso: uv run python etapa2c1.py
Lê ../saida/2a/*.json + amostras, grava ../saida/2c1/:
  <nome>_limpo.webp   tira inteira sem texto
  <nome>_comparar.jpg antes | depois | área útil, recortado em cada balão
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from limpeza import limpar

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "saida" / "2c1"

if __name__ == "__main__":
    SAIDA.mkdir(parents=True, exist_ok=True)
    for js in sorted((RAIZ / "saida" / "2a").glob("*.json")):
        dados = json.loads(js.read_text())
        arr = np.array(Image.open(RAIZ / "amostras" / dados["arquivo"]).convert("RGB"))
        t0 = time.time()
        limpo, infos = limpar(arr, dados["textos"])
        dt = time.time() - t0
        Image.fromarray(limpo).save(SAIDA / f"{js.stem}_limpo.webp", quality=90)

        tiles = []
        for t, inf in zip(dados["textos"], infos):
            b = t["balao"] or t["bbox"]
            y1, y2 = max(0, b[1] - 30), min(arr.shape[0], b[3] + 30)
            x1, x2 = max(0, b[0] - 30), min(arr.shape[1], b[2] + 30)
            antes = arr[y1:y2, x1:x2]
            depois = limpo[y1:y2, x1:x2]
            util = inf["util"][y1:y2, x1:x2]
            sobre = depois.copy()
            sobre[util > 0] = (sobre[util > 0] * 0.5 + np.array([0, 255, 0]) * 0.5).astype(np.uint8)
            linha = np.concatenate([antes, depois, sobre], axis=1)
            im = Image.fromarray(linha)
            im.thumbnail((900, 260))
            tiles.append(im)
            print(f"  {inf['metodo']:<6} liso={inf['liso']!s:<5} var={inf['var']:<5} fundo={inf['cor_fundo']}  {t['texto'][:50]}")
        if tiles:
            W = max(i.width for i in tiles)
            H = sum(i.height + 6 for i in tiles)
            m = Image.new("RGB", (W, H), (60, 60, 60))
            y = 0
            for i in tiles:
                m.paste(i, (0, y))
                y += i.height + 6
            m.save(SAIDA / f"{js.stem}_comparar.jpg", quality=85)
        print(f"{dados['arquivo']}: {len(infos)} textos limpos em {dt:.1f}s")
