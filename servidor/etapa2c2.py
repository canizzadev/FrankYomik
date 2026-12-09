"""Teste da etapa 2c-2: estilo de cada texto. Grava ../saida/2c2/<nome>.json."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from estilo import analisar_todos
from limpeza import limpar

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "saida" / "2c2"

if __name__ == "__main__":
    SAIDA.mkdir(parents=True, exist_ok=True)
    for js in sorted((RAIZ / "saida" / "2a").glob("*.json")):
        dados = json.loads(js.read_text())
        arr = np.array(Image.open(RAIZ / "amostras" / dados["arquivo"]).convert("RGB"))
        _, infos = limpar(arr, dados["textos"])
        print(dados["arquivo"])
        for t, e in zip(dados["textos"], analisar_todos(arr, dados["textos"], infos)):
            t["estilo"] = e
            m = e["medidas"]
            print(f"  {e['categoria']:<8} {e['fonte']:<26} cor={e['cor']} esp={m['esp_rel']} larg={m['larg_rel']} "
                  f"vt={m['var_traco']} incl={m['incl']}  {t['texto'][:30]}")
        (SAIDA / js.name).write_text(json.dumps(dados, ensure_ascii=False, indent=2))
