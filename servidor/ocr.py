"""OCR com Apple Vision (nativo do macOS): rápido, preciso, multilíngue."""
from __future__ import annotations

import io
import math

import Quartz  # noqa: F401  (registra tipos CoreGraphics)
import Vision
from Foundation import NSData
from PIL import Image

# Idioma de origem: None = detecção automática do Apple Vision (inglês,
# japonês, chinês, coreano, francês, alemão, italiano, espanhol, russo...).
# Texto japonês VERTICAL o Vision não lê: ver vertical.py.
IDIOMAS: list[str] | None = None


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def ler(img: Image.Image, idiomas: list[str] | None = None) -> list[dict]:
    """Lê linhas de texto. Retorna [{texto, conf, bbox, angulo}] em pixels da imagem dada."""
    w, h = img.size
    dados = _png_bytes(img.convert("RGB"))
    ns = NSData.dataWithBytes_length_(dados, len(dados))
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(ns, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(True)
    idiomas = idiomas or IDIOMAS
    if idiomas:
        req.setRecognitionLanguages_(idiomas)
    else:
        req.setAutomaticallyDetectsLanguage_(True)
    ok, _err = handler.performRequests_error_([req], None)
    if not ok:
        return []
    linhas = []
    for obs in req.results() or []:
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        c = cand[0]
        bb = obs.boundingBox()  # normalizado, origem embaixo-esquerda
        x1 = bb.origin.x * w
        y2 = (1 - bb.origin.y) * h
        x2 = x1 + bb.size.width * w
        y1 = y2 - bb.size.height * h
        # ângulo da linha (graus, anti-horário na tela) pelos cantos de cima do
        # quadrilátero que o Vision devolve (texto inclinado vem girado)
        try:
            tl, tr = obs.topLeft(), obs.topRight()
            ang = math.degrees(math.atan2((tr.y - tl.y) * h, (tr.x - tl.x) * w))
        except Exception:
            ang = 0.0
        linhas.append({
            "texto": str(c.string()),
            "conf": round(float(c.confidence()), 3),
            "bbox": [int(x1), int(y1), int(x2), int(y2)],
            "angulo": round(ang, 1),
        })
    linhas.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
    return linhas


def ler_regiao(img: Image.Image, bbox: list[int], margem: int = 8,
               idiomas: list[str] | None = None) -> dict:
    """OCR de uma região recortada (ampliada 2x se pequena). Junta as linhas."""
    x1, y1, x2, y2 = bbox
    W, H = img.size
    box = (max(0, x1 - margem), max(0, y1 - margem), min(W, x2 + margem), min(H, y2 + margem))
    recorte = img.crop(box)
    escala = 2 if max(recorte.size) < 400 else 1
    if escala > 1:
        recorte = recorte.resize((recorte.width * escala, recorte.height * escala), Image.LANCZOS)
    linhas = ler(recorte, idiomas)
    texto = " ".join(l["texto"] for l in linhas).strip()
    conf = min((l["conf"] for l in linhas), default=0.0)
    for l in linhas:  # volta p/ coordenadas da tira
        b = l["bbox"]
        l["bbox"] = [box[0] + b[0] // escala, box[1] + b[1] // escala,
                     box[0] + b[2] // escala, box[1] + b[3] // escala]
    return {"texto": texto, "conf": conf, "linhas": linhas}
