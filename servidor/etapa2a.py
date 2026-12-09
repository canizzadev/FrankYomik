"""Teste da etapa 2a: detecção + OCR nas amostras.

Uso: uv run python etapa2a.py [arquivo ...]
Saída em ../saida/2a/: <nome>.json e <nome>_caixas.jpg
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

from deteccao import _inter, _area, detectar
from ocr import ler_regiao

RAIZ = Path(__file__).resolve().parent.parent
AMOSTRAS = RAIZ / "amostras"
SAIDA = RAIZ / "saida" / "2a"
MARCA_DAGUA = re.compile(r"\b[\w-]+\s*\.\s*(com|net|org|io|gg|to)\b", re.I)
CORES = {"bubble": (0, 160, 255), "text_bubble": (0, 200, 0), "text_free": (255, 0, 200)}


def processar(caminho: Path) -> dict:
    img = Image.open(caminho).convert("RGB")
    t0 = time.time()
    regioes = detectar(img)
    t1 = time.time()

    baloes = [r for r in regioes if r["label"] == "bubble"]
    textos = []
    for r in regioes:
        if r["label"] == "bubble":
            continue
        o = ler_regiao(img, r["bbox"])
        if not o["texto"] or MARCA_DAGUA.search(o["texto"]):
            continue
        balao = max(baloes, key=lambda b: _inter(b["bbox"], r["bbox"]), default=None)
        if balao and _inter(balao["bbox"], r["bbox"]) < 0.5 * _area(r["bbox"]):
            balao = None
        textos.append({
            "tipo": r["label"], "score": r["score"], "bbox": r["bbox"],
            "balao": balao["bbox"] if balao else None,
            "texto": o["texto"], "conf_ocr": o["conf"],
            "linhas": [l["bbox"] for l in o["linhas"]],
        })
    t2 = time.time()

    # imagem de conferência (reduzida p/ caber na tela)
    dbg = img.copy()
    d = ImageDraw.Draw(dbg)
    for r in regioes:
        d.rectangle(r["bbox"], outline=CORES[r["label"]], width=4)
    for i, t in enumerate(textos):
        d.text((t["bbox"][0], max(0, t["bbox"][1] - 14)), str(i), fill=(255, 0, 0))
    SAIDA.mkdir(parents=True, exist_ok=True)
    dbg.save(SAIDA / f"{caminho.stem}_caixas.jpg", quality=80)

    res = {
        "arquivo": caminho.name, "tamanho": img.size,
        "tempo_deteccao_s": round(t1 - t0, 2), "tempo_ocr_s": round(t2 - t1, 2),
        "contagem": {k: sum(1 for r in regioes if r["label"] == k) for k in CORES},
        "textos": textos,
    }
    (SAIDA / f"{caminho.stem}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
    return res


if __name__ == "__main__":
    arqs = [Path(a) for a in sys.argv[1:]] or sorted(AMOSTRAS.glob("*.webp"))
    for a in arqs:
        r = processar(a)
        print(f"{r['arquivo']}: {r['contagem']} | det {r['tempo_deteccao_s']}s ocr {r['tempo_ocr_s']}s")
        for i, t in enumerate(r["textos"]):
            print(f"  [{i}] {t['tipo']:<11} {t['conf_ocr']:.2f} {t['texto'][:90]}")
