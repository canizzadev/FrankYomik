"""Teste da etapa 2c-3: pipeline completo nas amostras, antes/depois.

Uso: uv run python etapa2c3.py [idioma]
Grava ../saida/2c3/<nome>_traduzido.webp, <nome>_antes_depois.jpg, <nome>.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image

from pipeline import processar

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "saida" / "2c3"

if __name__ == "__main__":
    idioma = sys.argv[1] if len(sys.argv) > 1 else "pt-BR"
    SAIDA.mkdir(parents=True, exist_ok=True)
    contexto: list[tuple[str, str]] = []
    for arq in sorted((RAIZ / "amostras").glob("*.webp")):
        img = Image.open(arq).convert("RGB")
        out, meta = processar(img, idioma, contexto)
        contexto += [(t["texto"], t["traducao"]) for t in meta["textos"]]
        out.save(SAIDA / f"{arq.stem}_traduzido.webp", quality=90)
        (SAIDA / f"{arq.stem}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=str))
        tiles = []
        for t in meta["textos"]:
            b = t["balao"] or t["bbox"]
            box = (max(0, b[0] - 30), max(0, b[1] - 30), min(img.width, b[2] + 30), min(img.height, b[3] + 30))
            a, d = img.crop(box), out.crop(box)
            par = Image.new("RGB", (a.width * 2 + 8, a.height), (60, 60, 60))
            par.paste(a, (0, 0)); par.paste(d, (a.width + 8, 0))
            par.thumbnail((760, 300))
            tiles.append(par)
        if tiles:
            W = max(p.width for p in tiles); H = sum(p.height + 6 for p in tiles)
            m = Image.new("RGB", (W, H), (60, 60, 60)); y = 0
            for p in tiles:
                m.paste(p, (0, y)); y += p.height + 6
            m.save(SAIDA / f"{arq.stem}_antes_depois.jpg", quality=85)
        print(f"{arq.name}: {meta['tempos']} falhas={meta['falhas_encaixe']}")
        for t in meta["textos"]:
            e = t["encaixe"]
            print(f"   {t['estilo']['fonte']:<22} {t['estilo'].get('variante',''):<15} {e if e == 'falhou' else str(e['tamanho']) + ' m' + str(e.get('margem'))}  {t['traducao'][:50]}")
