"""Teste da etapa 2b: traduz os textos detectados na 2a.

Uso: uv run python etapa2b.py [idioma]   (padrão pt-BR)
Lê ../saida/2a/*.json (em ordem, como um capítulo) e grava ../saida/2b/<nome>.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from traducao import MODELO, traduzir

RAIZ = Path(__file__).resolve().parent.parent
ENTRADA = RAIZ / "saida" / "2a"
SAIDA = RAIZ / "saida" / "2b"

if __name__ == "__main__":
    idioma = sys.argv[1] if len(sys.argv) > 1 else "pt-BR"
    SAIDA.mkdir(parents=True, exist_ok=True)
    contexto: list[tuple[str, str]] = []
    tot_in = tot_out = 0
    for arq in sorted(ENTRADA.glob("*.json")):
        dados = json.loads(arq.read_text())
        originais = [t["texto"] for t in dados["textos"]]
        t0 = time.time()
        trad, uso = traduzir(originais, idioma, contexto)
        dt = time.time() - t0
        for t, tr in zip(dados["textos"], trad):
            t["traducao"] = tr
        dados["idioma"] = idioma
        (SAIDA / arq.name).write_text(json.dumps(dados, ensure_ascii=False, indent=2))
        contexto += list(zip(originais, trad))
        tot_in += uso.get("prompt_tokens", 0)
        tot_out += uso.get("completion_tokens", 0)
        print(f"\n{dados['arquivo']} ({dt:.1f}s, uso {uso})")
        for o, tr in zip(originais, trad):
            print(f"  {o}\n    → {tr}")
    print(f"\nModelo {MODELO} | tokens entrada {tot_in}, saída {tot_out}")
