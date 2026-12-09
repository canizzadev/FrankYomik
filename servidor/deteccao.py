"""Detecção de balões e texto em tiras longas de manhwa.

Modelo: ogkalu/comic-text-and-bubble-detector (RT-DETR-v2, Apache-2.0),
o mesmo usado pelo FrankYomik. Tiras de manhwa têm ~900x16000 px, então a
imagem é fatiada em blocos com sobreposição e as caixas são juntadas depois.
"""
from __future__ import annotations

import os
import threading

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import numpy as np
import torch
from PIL import Image

MODEL_ID = "ogkalu/comic-text-and-bubble-detector"
CONFIANCA = 0.35

_lock = threading.Lock()
_modelo = None
_proc = None
_device = None


def _carregar():
    global _modelo, _proc, _device
    with _lock:
        if _modelo is None:
            from transformers import RTDetrImageProcessor, RTDetrV2ForObjectDetection

            _proc = RTDetrImageProcessor.from_pretrained(MODEL_ID)
            _modelo = RTDetrV2ForObjectDetection.from_pretrained(MODEL_ID)
            _device = "mps" if torch.backends.mps.is_available() else "cpu"
            _modelo = _modelo.to(_device).eval()
    return _modelo, _proc, _device


def _fatias(altura: int, largura: int) -> list[tuple[int, int]]:
    """Blocos verticais de ~1.5x a largura, com sobreposição de 40%."""
    alt_bloco = int(largura * 1.5)
    if altura <= alt_bloco:
        return [(0, altura)]
    passo = int(alt_bloco * 0.6)
    tops = list(range(0, altura - alt_bloco, passo)) + [altura - alt_bloco]
    return [(t, t + alt_bloco) for t in sorted(set(tops))]


LOTE = 8  # fatias processadas juntas numa passada (bem mais rápido na GPU)


def _detectar_blocos(imgs: list[Image.Image]) -> list[list[dict]]:
    modelo, proc, device = _carregar()
    saida_total = []
    for i in range(0, len(imgs), LOTE):
        lote = imgs[i:i + LOTE]
        entradas = proc(images=lote, return_tensors="pt").to(device)
        with torch.no_grad():
            saida = modelo(**entradas)
        tam = torch.tensor([(im.height, im.width) for im in lote], device=device)
        resultados = proc.post_process_object_detection(saida, target_sizes=tam, threshold=CONFIANCA)
        for res in resultados:
            out = []
            for score, lab, box in zip(res["scores"], res["labels"], res["boxes"]):
                out.append({
                    "label": modelo.config.id2label[lab.item()],
                    "score": round(score.item(), 3),
                    "bbox": [int(v) for v in box.tolist()],
                })
            saida_total.append(out)
    return saida_total


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _inter(a, b):
    return _area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])


def _mesma_regiao(a, b) -> bool:
    i = _inter(a, b)
    if i == 0:
        return False
    menor = min(_area(a), _area(b)) or 1
    uniao = _area(a) + _area(b) - i
    return i / uniao > 0.3 or i / menor > 0.6


def _juntar(dets: list[dict]) -> list[dict]:
    """Agrupa a mesma região vista em blocos vizinhos.

    Prefere a caixa que não encosta na borda interna do bloco (está inteira).
    Se todas foram cortadas (balão maior que a sobreposição), une as caixas.
    """
    dets = sorted(dets, key=lambda d: -d["score"])
    grupos: list[list[dict]] = []
    for d in dets:
        for g in grupos:
            if g[0]["label"] == d["label"] and any(_mesma_regiao(d["bbox"], o["bbox"]) for o in g):
                g.append(d)
                break
        else:
            grupos.append([d])

    finais = []
    for g in grupos:
        inteiras = [d for d in g if not d["cortada"]]
        if inteiras:
            esc = max(inteiras, key=lambda d: (d["score"], _area(d["bbox"])))
            bbox = esc["bbox"]
        else:
            bbox = [min(d["bbox"][0] for d in g), min(d["bbox"][1] for d in g),
                    max(d["bbox"][2] for d in g), max(d["bbox"][3] for d in g)]
        finais.append({"label": g[0]["label"], "score": max(d["score"] for d in g), "bbox": bbox})
    return finais


def detectar(img: Image.Image) -> list[dict]:
    """Retorna regiões {label, score, bbox[x1,y1,x2,y2]} em coordenadas da tira inteira."""
    img = img.convert("RGB")
    w, h = img.size
    todas = []
    fatias = _fatias(h, w)
    blocos = [img.crop((0, top, w, bot)) for top, bot in fatias]
    # pula fatias lisas (fundo de cor única: comum entre quadros de manhwa)
    uteis = [i for i, b in enumerate(blocos) if float(np.asarray(b.convert("L"), np.float32).std()) > 4.0]
    dets_uteis = _detectar_blocos([blocos[i] for i in uteis])
    dets_por = {i: d for i, d in zip(uteis, dets_uteis)}
    for i, (top, bot) in enumerate(fatias):
        dets = dets_por.get(i, [])
        for d in dets:
            x1, y1, x2, y2 = d["bbox"]
            borda_cima = i > 0 and y1 <= 4
            borda_baixo = i < len(fatias) - 1 and y2 >= (bot - top) - 4
            d["bbox"] = [x1, y1 + top, x2, y2 + top]
            d["cortada"] = borda_cima or borda_baixo
            todas.append(d)
    regs = _juntar(todas)
    # texto visto como "text_bubble" e "text_free" ao mesmo tempo: fica um só
    tb = [r for r in regs if r["label"] == "text_bubble"]
    regs = [r for r in regs if not (r["label"] == "text_free" and any(
        _inter(r["bbox"], t["bbox"]) > 0.5 * min(_area(r["bbox"]), _area(t["bbox"])) for t in tb))]
    return sorted(regs, key=lambda d: (d["bbox"][1], d["bbox"][0]))
