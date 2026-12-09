"""Gera as imagens do README (docs/imagens/) a partir de páginas de Pepper&Carrot.

Pepper&Carrot © David Revoy — www.peppercarrot.com — licença CC BY 4.0.
As páginas originais ficam em amostras-livres/ (fora do git); só as imagens
geradas, reduzidas, vão para docs/imagens/.

Uso: uv run python demo_readme.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from limpeza import limpar
from pipeline import extrair_textos, processar

RAIZ = Path(__file__).resolve().parent.parent
FONTE = RAIZ / "amostras-livres"
SAIDA = RAIZ / "docs" / "imagens"
CINZA = (38, 38, 44)
VERDE, LARANJA = (52, 199, 89), (255, 149, 0)
_rotulo = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 22)


def _salvar(img: Image.Image, nome: str, largura: int = 1000) -> None:
    img = img.convert("RGB")
    if img.width > largura:
        img = img.resize((largura, round(img.height * largura / img.width)), Image.LANCZOS)
    img.save(SAIDA / nome, quality=82, optimize=True, progressive=True)
    print("  ", nome, img.size)


def _lado_a_lado(imgs: list[Image.Image], rotulos: list[str] | None = None, gap: int = 12) -> Image.Image:
    h = max(i.height for i in imgs)
    topo = 40 if rotulos else 0
    out = Image.new("RGB", (sum(i.width for i in imgs) + gap * (len(imgs) - 1), h + topo), CINZA)
    d = ImageDraw.Draw(out)
    x = 0
    for k, im in enumerate(imgs):
        out.paste(im, (x, topo))
        if rotulos:
            d.text((x + 10, 8), rotulos[k], font=_rotulo, fill="white")
        x += im.width + gap
    return out


def _empilhar(imgs: list[Image.Image], gap: int = 12) -> Image.Image:
    w = max(i.width for i in imgs)
    out = Image.new("RGB", (w, sum(i.height for i in imgs) + gap * (len(imgs) - 1)), CINZA)
    y = 0
    for im in imgs:
        out.paste(im, (0, y)); y += im.height + gap
    return out


def _deteccao(img: Image.Image, textos: list[dict]) -> Image.Image:
    """Caixas verdes = balões; laranja = onde está o texto."""
    out = img.copy()
    d = ImageDraw.Draw(out)
    for t in textos:
        if t.get("balao"):
            d.rectangle(t["balao"], outline=VERDE, width=5)
        d.rectangle(t["bbox"], outline=LARANJA, width=4)
    return out


ESTILO_SERIE: dict = {}  # todas as páginas como a mesma série (fontes travadas, como no uso real)


def _pagina(nome: str):
    img = Image.open(FONTE / nome).convert("RGB")
    textos = extrair_textos(img)
    limpo, _ = limpar(np.array(img), textos)
    final, meta = processar(img, "pt-BR", [], estilo_serie=ESTILO_SERIE)
    return img, textos, Image.fromarray(limpo), final, meta


def main() -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    print("gerando em", SAIDA)

    # 1) capa: página inteira antes → depois
    img, textos, limpo, final, _ = _pagina("en_E06P01.jpg")
    _salvar(_lado_a_lado([img, final], ["Original (inglês)", "Traduzido (português)"]), "capa.jpg", 1200)

    # 2) passo a passo num quadro da mesma página
    quadro = (0, 975, 1200, 1290)
    passos = [img.crop(quadro), _deteccao(img, textos).crop(quadro), limpo.crop(quadro), final.crop(quadro)]
    rot = ["1. Original", "2. Acha balões (verde) e texto (laranja)", "3. Apaga só as letras",
           "4. Escreve a tradução"]
    linhas = [_lado_a_lado([p], [r]) for p, r in zip(passos, rot)]
    _salvar(_empilhar(linhas), "passo-a-passo.jpg", 1000)

    # 3) fundos e estilos diferentes
    casos = []
    for nome, caixa, rotulo in [
        ("en_E29P01.jpg", (0, 0, 1200, 900), "Balões pretos com letra branca + caixa de narração colorida"),
        ("en_E06P03.jpg", (0, 160, 1200, 620), "Balão de grito"),
        ("en_E11P02.jpg", (0, 280, 1200, 760), "Grito em balão espinhoso"),
        ("en_E22P02.jpg", (0, 600, 1200, 1300), "Vários balões e legenda no mesmo quadro"),
    ]:
        a, _t, _l, f, _m = _pagina(nome)
        casos.append(_lado_a_lado([a.crop(caixa), f.crop(caixa)], [rotulo, "→ traduzido"]))
    for k, c in enumerate(casos, 1):
        _salvar(c, f"caso-{k}.jpg", 1200)

    # 4) outros idiomas de origem
    quadro = (0, 380, 600, 1100)
    pares = []
    for l, rotulo in [("ja", "Japonês"), ("kr", "Coreano"), ("cn", "Chinês"), ("fr", "Francês")]:
        a, _t, _l, f, _m = _pagina(f"{l}_E06P01.jpg")
        pares.append(_lado_a_lado([a.crop(quadro), f.crop(quadro)], [rotulo, "→ português"]))
    _salvar(_lado_a_lado(pares[:2]) if len(pares) >= 2 else pares[0], "idiomas-1.jpg", 1200)
    _salvar(_lado_a_lado(pares[2:4]), "idiomas-2.jpg", 1200)


if __name__ == "__main__":
    sys.exit(main())
