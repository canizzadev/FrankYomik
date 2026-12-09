"""Texto japonês VERTICAL (mangá "raw"), que o Apple Vision não lê.

Usa o modelo manga-ocr (kha-white/manga-ocr-base, Apache-2.0), treinado em
balões de mangá: lê o recorte inteiro, vertical ou horizontal, e devolve o
texto. Só é chamado quando o bloco tem cara de coluna vertical e o Vision
falhou — o resto do pipeline não muda.

Modelo baixado uma vez para o cache do Hugging Face; o servidor liga com
HF_HUB_OFFLINE=1 (não consulta a internet).
"""
from __future__ import annotations

import re
import threading

import torch
from PIL import Image

REPO = "kha-white/manga-ocr-base"

_modelo = None
_proc = None
_vocab: list[str] = []
_especiais: set[int] = set()
_dev = "cpu"
_lock = threading.Lock()


def _carregar():
    global _modelo, _proc, _vocab, _especiais, _dev
    with _lock:
        if _modelo is not None:
            return
        from huggingface_hub import hf_hub_download
        from transformers import ViTImageProcessor, VisionEncoderDecoderModel

        _proc = ViTImageProcessor.from_pretrained(REPO)
        modelo = VisionEncoderDecoderModel.from_pretrained(REPO).eval()
        # o tokenizador original pede MeCab só p/ CODIFICAR; aqui só decodificamos,
        # então basta o vocabulário (1 caractere por token)
        with open(hf_hub_download(REPO, "vocab.txt"), encoding="utf-8") as f:
            _vocab = [l.rstrip("\n") for l in f]
        _especiais = {i for i, t in enumerate(_vocab) if t.startswith("[") and t.endswith("]")}
        dev = "mps" if torch.backends.mps.is_available() else "cpu"
        try:
            modelo = modelo.to(dev)
        except Exception:
            dev = "cpu"
        _modelo, _dev = modelo, dev


def _pos(texto: str) -> str:
    """Mesma limpeza do manga-ocr: sem espaços, reticências normalizadas."""
    texto = "".join(texto.split())
    texto = texto.replace("…", "...")
    texto = re.sub("[・.]{2,}", lambda m: (m.end() - m.start()) * ".", texto)
    return texto


def ler(img: Image.Image) -> str:
    """Texto do recorte (um balão)."""
    _carregar()
    x = _proc(img.convert("L").convert("RGB"), return_tensors="pt").pixel_values.to(_dev)
    with _lock, torch.no_grad():
        ids = _modelo.generate(x, max_length=300)[0].tolist()
    texto = "".join(_vocab[i] for i in ids if i not in _especiais and i < len(_vocab))
    return _pos(texto.replace("##", ""))


def parece_vertical(caixa: list[int], linhas: list[dict]) -> bool:
    """Bloco alto e estreito em que o Vision não leu nada útil (ou só leu
    pedacinhos de 1-2 caracteres, como faz com colunas verticais)."""
    w, h = caixa[2] - caixa[0], caixa[3] - caixa[1]
    if h < 1.3 * w:
        return False
    if not linhas:
        return True
    latinas = sum(c.isascii() and c.isalpha() for l in linhas for c in l["texto"])
    if latinas >= 4:  # o Vision já leu letras latinas de verdade: não é coluna japonesa
        return False
    curtas = sum(len(l["texto"].strip()) <= 2 for l in linhas)
    return curtas * 2 >= len(linhas)


def _corridas(perfil, minimo: int, juntar: int) -> list[tuple[int, int]]:
    """Trechos contínuos onde o perfil tem tinta (lacunas < juntar são unidas)."""
    runs, ini = [], None
    for i, v in enumerate(perfil):
        if v and ini is None:
            ini = i
        elif not v and ini is not None:
            runs.append([ini, i]); ini = None
    if ini is not None:
        runs.append([ini, len(perfil)])
    unidos: list[list[int]] = []
    for r in runs:
        if unidos and r[0] - unidos[-1][1] < juntar:
            unidos[-1][1] = r[1]
        else:
            unidos.append(r)
    return [(a, b) for a, b in unidos if b - a >= minimo]


def celulas(img: Image.Image, caixa: list[int]) -> tuple[list[list[int]], int]:
    """Caixas de cada caractere das colunas verticais (p/ apagar e medir a letra
    como nos textos horizontais) e o número de colunas."""
    import numpy as np

    x1, y1, x2, y2 = caixa
    cinza = np.asarray(img.crop((x1, y1, x2, y2)).convert("L"), dtype=np.float32)
    fundo = float(np.median(cinza))
    tinta = np.abs(cinza - fundo) > 60
    if not tinta.any():
        return [list(caixa)], 1
    colunas = _corridas(tinta.sum(0) > 0, minimo=4, juntar=3)
    caixas = []
    for a, b in colunas:
        larg = b - a
        for c, d in _corridas(tinta[:, a:b].sum(1) > 0, minimo=2, juntar=max(2, larg // 5)):
            caixas.append([x1 + a, y1 + c, x1 + b, y1 + d])
    return (caixas or [list(caixa)]), max(1, len(colunas))
