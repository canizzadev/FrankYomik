"""Pipeline completo de uma tira: detectar → ler → ordenar → traduzir → limpar → estilo → desenhar.

Item que o tradutor marcou como ruído (OCR leu pedaço do desenho) sai de tudo:
não é apagado nem desenhado, o original fica intacto.
"""
from __future__ import annotations

import re
import time

import numpy as np
from PIL import Image

from deteccao import _area, _inter, detectar
from desenho import desenhar, layout
from estilo import analisar_todos
from limpeza import limpar
from ocr import ler, ler_regiao
import vertical
from ordem import ordenar
from traducao import sem_marcas, traduzir_com_glossario

MARCA_DAGUA = re.compile(r"\b[\w-]+\s*\.\s*(com|net|org|io|gg|to)\b", re.I)


def _uniao(caixas):
    return [min(c[0] for c in caixas), min(c[1] for c in caixas),
            max(c[2] for c in caixas), max(c[3] for c in caixas)]


def _expandir(b, px):
    return [b[0] - px, b[1] - px, b[2] + px, b[3] + px]


def _balao_de(caixa, baloes):
    """Balão que contém a maior parte da caixa (ou None)."""
    melhor = max(baloes, key=lambda b: _inter(b["bbox"], caixa), default=None)
    if melhor and _inter(melhor["bbox"], caixa) >= 0.5 * max(1, _area(caixa)):
        return melhor["bbox"]
    return None


def _sem_caixa(c: str) -> bool:
    """Letra de escrita sem vogal/maiúscula à moda latina (CJK, kana, hangul, tailandês...)."""
    return c.isalpha() and not c.isascii() and c.lower() == c.upper() and ord(c) > 0x2E7F


def _texto_valido(t: str) -> bool:
    if MARCA_DAGUA.search(t):
        return False
    letras = [c for c in t if c.isalpha()]
    if sum(_sem_caixa(c) for c in letras) >= 1:  # japonês/chinês/coreano: sem regra de vogal
        return len(letras) >= 1
    return len(letras) >= 2 and any(c.lower() in "aeiouyäöüàâéèêëíîïóôúûùāēīōū" for c in letras)


def _linhas_soltas(img: Image.Image, ocupadas: list[list[int]]) -> list[list[int]]:
    """Apple Vision na tira inteira (em fatias): linhas de texto que o detector
    de balões não pegou (texto solto, narração, texto vazando do balão)."""
    w, h = img.size
    alt, passo = 1400, 1200
    achadas = []
    for top in range(0, max(1, h - 200), passo):
        bot = min(h, top + alt)
        for l in ler(img.crop((0, top, w, bot))):
            b = l["bbox"]
            b = [b[0], b[1] + top, b[2], b[3] + top]
            if l["conf"] < 0.5 or (b[3] - b[1]) < 10 or not _texto_valido(l["texto"]):
                continue
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if any(o[0] <= cx <= o[2] and o[1] <= cy <= o[3] for o in ocupadas):
                continue
            if any(_inter(b, a) > 0.5 * _area(b) for a in achadas):  # repetida na sobreposição
                continue
            achadas.append(b)
    return achadas


def _agrupar(caixas: list[list[int]]) -> list[list[int]]:
    """Junta caixas próximas (linhas do mesmo bloco de texto)."""
    grupos = [list(c) for c in caixas]
    mudou = True
    while mudou:
        mudou = False
        for i in range(len(grupos)):
            for j in range(i + 1, len(grupos)):
                a, b = grupos[i], grupos[j]
                folga = int(0.7 * min(a[3] - a[1], b[3] - b[1], 80))
                if _inter(_expandir(a, folga), b) > 0:
                    grupos[i] = _uniao([a, b])
                    del grupos[j]
                    mudou = True
                    break
            if mudou:
                break
    return grupos


def extrair_textos(img: Image.Image) -> list[dict]:
    regioes = detectar(img)
    baloes = [r for r in regioes if r["label"] == "bubble"]
    det = [r for r in regioes if r["label"] != "bubble"]

    # 1) junta pedaços de texto do mesmo balão numa região só (evita 2 fontes
    #    e inglês sobrando no meio)
    por_balao: dict[tuple, list[list[int]]] = {}
    soltas = []
    for r in det:
        bb = _balao_de(r["bbox"], baloes)
        if bb:
            por_balao.setdefault(tuple(bb), []).append(r["bbox"])
        else:
            soltas.append(r["bbox"])
    blocos = [(_uniao(cs), list(bb)) for bb, cs in por_balao.items()]
    blocos += [(c, None) for c in _agrupar(soltas)]

    # 2) texto que o detector não viu (Apple Vision na tira inteira)
    ocupadas = [_expandir(c, 6) for c, _ in blocos]
    extras = _agrupar(_linhas_soltas(img, ocupadas))
    for c in extras:
        bb = _balao_de(c, baloes)
        # caiu num balão que já tem texto: junta ao bloco desse balão
        alvo = next((k for k, (_, b) in enumerate(blocos) if bb and b == bb), None)
        if alvo is not None:
            blocos[alvo] = (_uniao([blocos[alvo][0], c]), bb)
        else:
            blocos.append((c, bb))

    # 3) lê cada bloco inteiro de uma vez
    textos = []
    for caixa, bb in blocos:
        o = ler_regiao(img, caixa)
        if vertical.parece_vertical(caixa, o["linhas"]):
            # coluna de japonês vertical: o Vision não lê → manga-ocr no balão todo
            try:
                tv = vertical.ler(img.crop(tuple(caixa)))
            except Exception:
                tv = ""
            if tv and _escrita(tv):
                cel, _ncol = vertical.celulas(img, caixa)
                o = {"texto": tv, "conf": 1.0, "vertical": True,
                     "linhas": [{"bbox": c, "angulo": 0.0} for c in cel]}
        if not o["texto"] or MARCA_DAGUA.search(o["texto"]) or not _texto_valido(o["texto"]):
            continue
        linhas = [l["bbox"] for l in o["linhas"]]
        textos.append({
            "tipo": "text_bubble" if bb else "text_free",
            "bbox": _uniao([caixa] + linhas), "balao": bb,
            "texto": o["texto"], "linhas": linhas,
            "angulos": [l.get("angulo", 0.0) for l in o["linhas"]],
            "vertical": bool(o.get("vertical")),
        })
        if o.get("vertical"):
            textos[-1]["n_linhas"] = 0  # tradução horizontal: o layout escolhe as linhas
    _reler_fora_da_escrita(img, textos)
    # scan já traduzida (texto em alfabeto latino): onomatopeia coreana/japonesa/
    # chinesa solta no desenho fica como está (é arte, como faziam as versões antigas)
    latinas = sum(1 for t in textos if not _escrita(t["texto"]))
    if latinas and latinas * 2 >= len(textos):
        textos = [t for t in textos if t["balao"] is not None or not _escrita(t["texto"])]
    # tira: de cima p/ baixo; página de mangá: quadros da direita p/ a esquerda
    return ordenar(textos, img)


def _escrita(t: str) -> str | None:
    """Idioma do Vision pela escrita do texto (só p/ japonês/coreano/chinês)."""
    if any("\u3040" <= c <= "\u30ff" for c in t):
        return "ja-JP"
    if any("\uac00" <= c <= "\ud7af" or "\u1100" <= c <= "\u11ff" for c in t):
        return "ko-KR"
    if any("\u4e00" <= c <= "\u9fff" for c in t):
        return "zh-Hans"
    return None


def _reler_fora_da_escrita(img: Image.Image, textos: list[dict]) -> None:
    """Página em japonês/coreano/chinês: falas curtas que a detecção automática leu
    como letras latinas (ex.: "コモナ!" em negrito → "JEt!") são lidas de novo
    forçando o idioma da página."""
    from collections import Counter
    votos = Counter(e for e in (_escrita(t["texto"]) for t in textos) if e)
    if not votos or sum(votos.values()) < max(2, len(textos) // 2):
        return
    idioma = votos.most_common(1)[0][0]
    for t in textos:
        if _escrita(t["texto"]) or len(t["texto"]) > 12:
            continue
        o = ler_regiao(img, t["bbox"], idiomas=[idioma])
        if o["texto"] and _escrita(o["texto"]) and o["conf"] >= 0.3:
            t["texto"] = o["texto"]


def _lum(c) -> float:
    v = [x / 255 for x in c]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contraste(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def garantir_leitura(est: dict, limpo: np.ndarray, caixa: list[int]) -> None:
    """Se a cor medida quase some no fundo (já limpo), troca por preto/branco
    e põe contorno da cor oposta. Fundo irregular (desenho) também ganha contorno."""
    h, w = limpo.shape[:2]
    x1, y1, x2, y2 = max(0, caixa[0]), max(0, caixa[1]), min(w, caixa[2]), min(h, caixa[3])
    if x2 <= x1 or y2 <= y1:
        return
    reg = limpo[y1:y2, x1:x2].reshape(-1, 3).astype(np.float32)
    fundo = [int(v) for v in np.median(reg, axis=0)]
    irregular = float(np.percentile(np.linalg.norm(reg - np.array(fundo), axis=1), 75)) > 30
    cor = est["cor"]
    if contraste(cor, fundo) < 3.0:
        preto, branco = (0, 0, 0), (255, 255, 255)
        cor = list(preto if contraste(preto, fundo) >= contraste(branco, fundo) else branco)
        est["cor"] = cor
        est["cor_ajustada"] = True
    sem_balao = est.get("_sem_balao", False)
    pouco = contraste(est["cor"], fundo) < 4.5
    if (est.get("cor_ajustada") or (sem_balao and irregular and pouco)) and not est.get("contorno"):
        est["contorno"] = [255, 255, 255] if _lum(cor) < 0.5 else [0, 0, 0]


def processar(img: Image.Image, idioma: str = "pt-BR",
              contexto: list[tuple[str, str]] | None = None,
              glossario: dict[str, str] | None = None,
              estilo_serie: dict | None = None) -> tuple[Image.Image, dict]:
    """Traduz a imagem. glossario: termos da série (origem → tradução), só leitura;
    os termos novos voltam em meta["termos_novos"]. estilo_serie: memória de
    estilo da série (fontes travadas por papel etc.; alterada aqui; só RAM)."""
    img = img.convert("RGB")
    tempos = {}
    t = time.time()
    textos = extrair_textos(img)
    tempos["detectar_ler"] = time.time() - t

    t = time.time()
    trads, uso, termos = traduzir_com_glossario(
        [x["texto"] for x in textos], idioma, contexto, glossario,
        soltos=[x.get("balao") is None for x in textos])
    tempos["traduzir"] = time.time() - t

    # ruído (tradução vazia): fora de tudo, o original fica como está
    ruido = [{"texto": x["texto"], "bbox": x["bbox"]} for x, tr in zip(textos, trads)
             if not sem_marcas(tr).strip()]
    pares = [(x, tr) for x, tr in zip(textos, trads) if sem_marcas(tr).strip()]
    textos = [x for x, _ in pares]
    trads = [tr for _, tr in pares]

    t = time.time()
    arr = np.array(img)
    limpo, infos = limpar(arr, textos)
    estilos = analisar_todos(arr, textos, infos, idioma, trads, estilo_serie)
    tempos["limpar_estilo"] = time.time() - t

    t = time.time()
    saida = Image.fromarray(limpo)
    falhas = 0
    for x, tr, inf, est in zip(textos, trads, infos, estilos):
        x["traducao"] = sem_marcas(tr)  # sem asteriscos (vai p/ contexto)
        if x["traducao"] != tr:
            x["enfase"] = tr
        x["estilo"] = {k: v for k, v in est.items() if k not in ("perfil_fonte", "_sem_balao")}
        b = x["bbox"]
        est["_sem_balao"] = x.get("balao") is None
        garantir_leitura(est, limpo, b)
        ang = est.get("angulo") or 0.0
        plano = layout(inf["util"], tr, est, x.get("n_linhas", len(x.get("linhas") or [])),
                       centro=((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), idioma=idioma, angulo=ang,
                       tinta=inf.get("letras") if x.get("balao") is None else None)
        if plano is None:
            # não coube nem com margem mínima: desenha numa área maior em volta
            # (melhor um pouco fora do balão do que um buraco vazio)
            h_, w_ = limpo.shape[:2]
            bw, bh = b[2] - b[0], b[3] - b[1]
            area = np.zeros((h_, w_), np.uint8)
            area[max(0, b[1] - bh // 2):min(h_, b[3] + bh // 2),
                 max(0, b[0] - bw // 3):min(w_, b[2] + bw // 3)] = 255
            plano = layout(area, tr, est, x.get("n_linhas", len(x.get("linhas") or [])),
                           centro=((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), idioma=idioma, angulo=ang,
                       tinta=inf.get("letras") if x.get("balao") is None else None)
        if plano is None:
            falhas += 1
            x["encaixe"] = "falhou"
            continue
        x["encaixe"] = {"tamanho": plano["tamanho"], "linhas": plano["linhas"], "margem": plano["margem"],
                        "angulo": plano.get("angulo", 0.0), "hifen": plano.get("hifen", False)}
        desenhar(saida, plano, est)
    tempos["desenhar"] = time.time() - t
    return saida, {"textos": textos, "uso": uso, "tempos": {k: round(v, 2) for k, v in tempos.items()},
                   "falhas_encaixe": falhas, "ruido": ruido, "termos_novos": termos}
