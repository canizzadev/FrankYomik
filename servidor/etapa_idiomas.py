"""Teste: páginas em vários idiomas de origem (Pepper&Carrot, CC BY 4.0) → pt-BR.

Uso: uv run python etapa_idiomas.py [arquivos...]   (padrão: amostras-livres/*_E06P01.jpg)
Grava ../saida/idiomas/<nome>_antes_depois.jpg e imprime o texto lido e a tradução.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

from pipeline import processar

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "saida" / "idiomas"

if __name__ == "__main__":
    SAIDA.mkdir(parents=True, exist_ok=True)
    arqs = [Path(a) for a in sys.argv[1:]] or sorted((RAIZ / "amostras-livres").glob("*_E06P01.jpg"))
    for arq in arqs:
        img = Image.open(arq).convert("RGB")
        out, meta = processar(img, "pt-BR", [])
        par = Image.new("RGB", (img.width * 2 + 10, img.height), (60, 60, 60))
        par.paste(img, (0, 0)); par.paste(out, (img.width + 10, 0))
        par.thumbnail((1400, 1400)); par.save(SAIDA / f"{arq.stem}_antes_depois.jpg", quality=85)
        print(f"== {arq.name}  falhas={meta['falhas_encaixe']}  ruido={len(meta.get('ruido', []))}")
        for t in meta["textos"]:
            print(f"   {t['texto'][:40]!r:44} → {t['traducao'][:50]}")
