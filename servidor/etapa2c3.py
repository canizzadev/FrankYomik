"""Teste da etapa 2c-3: pipeline completo nas amostras, antes/depois.

Uso: uv run python etapa2c3.py [idioma] [--serie]
  --serie: as amostras contam como a MESMA série e o mesmo capítulo (fontes
  travadas, glossário e medidas da fala compartilhados, como no servidor)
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
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    idioma = args[0] if args else "pt-BR"
    serie = "--serie" in sys.argv
    SAIDA.mkdir(parents=True, exist_ok=True)
    contexto: list[tuple[str, str]] = []
    glossario: dict[str, str] = {}
    estilo_serie: dict | None = {"capitulo": "teste"} if serie else None
    usadas: dict[str, set] = {}
    for arq in sorted((RAIZ / "amostras").glob("*.webp")):
        img = Image.open(arq).convert("RGB")
        out, meta = processar(img, idioma, contexto, glossario if serie else None,
                              estilo_serie if serie else None)
        if serie:
            glossario.update(meta.get("termos_novos") or {})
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
            est = t['estilo']
            usadas.setdefault(est.get('papel', '?'), set()).add(est['fonte'].split('/')[0])
            print(f"   {est.get('papel', ''):<10} {est['fonte']:<32} {est.get('variante',''):<16} {e if e == 'falhou' else str(e['tamanho']) + ' m' + str(e.get('margem'))}  {t['traducao'][:50]}")
    print("famílias por papel:", {p: sorted(f) for p, f in usadas.items()})
    if estilo_serie is not None:
        print("travadas na série:", estilo_serie.get("fontes"), "clima:", estilo_serie.get("clima_cap"))
