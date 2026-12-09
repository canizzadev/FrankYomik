"""Catálogo de fontes livres + escolha da mais parecida com o original.

Cada fonte é desenhada uma vez e medida com as MESMAS métricas usadas no
texto original (espessura, largura por letra, inclinação, variação do traço).
Na hora de traduzir, escolhe a fonte da categoria com medidas mais próximas.
Perfis ficam em cache em fontes/perfis.json (refeitos sozinhos quando o
arquivo da fonte muda: tamanho/data).

Fontes:
- arquivos soltos em fontes/ (nome = nome do arquivo sem extensão);
- famílias em pastas fontes/<Familia>/*.ttf|otf (nome = "Familia/arquivo").
  Regular/Bold/Italic/BoldItalic são detectados pela tabela de nomes da fonte
  (peso, bits de negrito/itálico) ou, na falta, pelo nome do arquivo.
O catalogo.json pode citar um arquivo ou o nome de uma família (pasta).
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

PASTA = Path(__file__).resolve().parent / "fontes"
CACHE = PASTA / "perfis.json"
EXTENSOES = {".ttf", ".otf"}

# catálogo editável: fontes/catalogo.json (categoria → arquivos ou famílias)
_CAT = json.loads((PASTA / "catalogo.json").read_text())
AMOSTRA_ALTA = "THE BROWN FOX HAD WILD MAKERS"  # sem letras que descem (Q, J)
AMOSTRA_MISTA = "The brown fox had wild makers"
# caracteres que a fonte precisa ter p/ cada idioma (latinos; CJK usa outra fonte)
CHARS_IDIOMA = {"pt-BR": "ãõçáéíóúâêôàÃÕÇÁÉÍÓÚÂÊÔÀ", "es": "ñáéíóúüÑ¿¡", "fr": "éèêàçùœ", "de": "äöüßÄÖÜ"}
INCLINACAO_ITALICO = 0.2  # itálico de verdade sem valor no catálogo (~11°)

# troca de caracteres que nenhuma fonte boa tem (vazio = some)
EQUIVALENTES = {
    "“": '"', "”": '"', "„": '"', "‟": '"', "«": '"', "»": '"', "‘": "'", "’": "'",
    "‚": "'", "‛": "'", "′": "'", "″": '"', "…": "...", "—": "-", "–": "-", "―": "-",
    "‐": "-", "‑": "-", "−": "-", "～": "~", "〜": "~", "·": ".", "•": ".", "¿": "",
    "¡": "", "\u00a0": " ", "\u200b": "", "♥": "", "♡": "", "♪": "", "★": "", "☆": "",
}

_PALAVRAS_NEGRITO = re.compile(r"bold|black|heavy|extrabold|ultrabold|semibold|demibold", re.I)
_PALAVRAS_ITALICO = re.compile(r"italic|oblique|slanted|inclined", re.I)


# ---------------------------------------------------------------- registro

def _assinatura(arq: Path) -> list[int]:
    st = arq.stat()
    return [int(st.st_size), int(st.st_mtime)]


def _info_arquivo(arq: Path, familia_pasta: str | None) -> dict:
    """Família, peso e estilo de um arquivo de fonte."""
    nome_arq = arq.stem
    peso, italico, negrito_bit, sub, fam = 400, False, False, "", ""
    variavel = False
    try:
        tt = TTFont(str(arq), lazy=True, fontNumber=0)
        nomes = tt["name"]
        fam = nomes.getDebugName(16) or nomes.getDebugName(1) or ""
        sub = nomes.getDebugName(17) or nomes.getDebugName(2) or ""
        if "OS/2" in tt:
            os2 = tt["OS/2"]
            peso = int(os2.usWeightClass)
            italico = bool(os2.fsSelection & 1)
            negrito_bit = bool(os2.fsSelection & 32)
        if "post" in tt and abs(float(tt["post"].italicAngle)) > 0.5:
            italico = True
        variavel = "fvar" in tt
        tt.close()
    except Exception:
        pass
    texto_estilo = f"{sub} {nome_arq.split('-')[-1] if '-' in nome_arq else ''}"
    if _PALAVRAS_ITALICO.search(texto_estilo):
        italico = True
    if negrito_bit or (_PALAVRAS_NEGRITO.search(texto_estilo) and peso < 600):
        peso = max(peso, 700 if re.search(r"(?<!semi)(?<!demi)bold|black|heavy", texto_estilo, re.I) else 600)
    familia = familia_pasta or fam or nome_arq.split("-")[0]
    return {"caminho": str(arq), "familia": familia, "peso": peso,
            "negrito": peso >= 600, "italico": italico, "variavel": variavel,
            "pasta": familia_pasta is not None}


@lru_cache(maxsize=1)
def registro() -> dict[str, dict]:
    """Todas as fontes instaladas: nome → informações."""
    reg: dict[str, dict] = {}
    if not PASTA.exists():
        return reg
    for item in sorted(PASTA.iterdir()):
        if item.name.startswith((".", "_")):
            continue
        if item.is_file() and item.suffix.lower() in EXTENSOES:
            reg[item.stem] = _info_arquivo(item, None)
        elif item.is_dir():
            for arq in sorted(item.rglob("*")):
                if arq.is_file() and arq.suffix.lower() in EXTENSOES and not arq.name.startswith("."):
                    reg[f"{item.name}/{arq.stem}"] = _info_arquivo(arq, item.name)
    return reg


def _chave_familia(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


@lru_cache(maxsize=1)
def familias() -> dict[str, list[str]]:
    """Família (normalizada) → nomes das fontes dela."""
    out: dict[str, list[str]] = {}
    for nome, inf in registro().items():
        out.setdefault(_chave_familia(inf["familia"]), []).append(nome)
    return out


def _irmas(nome: str) -> list[str]:
    inf = registro().get(nome)
    if not inf:
        return []
    return familias().get(_chave_familia(inf["familia"]), [nome])


def variante(nome: str, negrito: bool, italico: bool) -> str | None:
    """Fonte da mesma família com o estilo pedido (ou None se não houver)."""
    reg = registro()
    cands = [n for n in _irmas(nome) if reg[n]["italico"] == italico and reg[n]["negrito"] == negrito]
    if not cands:
        return None
    alvo = 700 if negrito else 400
    return min(cands, key=lambda n: (abs(reg[n]["peso"] - alvo), n != nome))


def variante_proxima(nome: str, negrito: bool, italico: bool) -> str:
    """Como variante(), mas cai p/ a mais parecida (itálico pesa mais) ou a própria."""
    return (variante(nome, negrito, italico) or variante(nome, not negrito, italico)
            or nome)


def resolver(entrada: str) -> str | None:
    """Item do catálogo (arquivo ou família) → nome de uma fonte instalada."""
    reg = registro()
    if entrada in reg:
        return entrada
    membros = familias().get(_chave_familia(entrada))
    if not membros:
        return None
    # representante: a "Regular" (sem itálico, peso mais perto de 400)
    return min(membros, key=lambda n: (reg[n]["italico"], abs(reg[n]["peso"] - 400), n))


def _montar_catalogo() -> tuple[dict[str, list[str]], dict[str, float]]:
    cats: dict[str, list[str]] = {}
    for cat, itens in _CAT["categorias"].items():
        nomes = []
        for e in itens:
            n = resolver(e)
            if n is None:
                print(f"[fontes] '{e}' do catálogo não encontrada em {PASTA}", file=sys.stderr)
            elif n not in nomes:
                nomes.append(n)
        cats[cat] = nomes
    if not cats.get("fala"):
        cats["fala"] = sorted(registro())[:1]
    cats.setdefault("reserva", [])
    incl: dict[str, float] = {}
    for chave, v in _CAT.get("inclinacao", {}).items():
        if chave in registro():
            incl[chave] = float(v)
        else:  # nome de família: vale p/ todas as fontes dela
            for n in familias().get(_chave_familia(chave), []):
                incl.setdefault(n, float(v))
    return cats, incl


CATEGORIAS, _INCL = _montar_catalogo()
# compatibilidade: código antigo lia este dicionário direto
INCLINACAO_FONTE: dict[str, float] = _INCL


def inclinacao_fonte(nome: str) -> float:
    """Inclinação própria da fonte (a medida automática erra em letra de mão)."""
    if nome in _INCL:
        return _INCL[nome]
    inf = registro().get(nome)
    return INCLINACAO_ITALICO if inf and inf["italico"] else 0.0


# ---------------------------------------------------------------- cobertura

@lru_cache(maxsize=256)
def _cmap_caminho(caminho_arq: str) -> frozenset[int]:
    """Caracteres que a fonte tem DE VERDADE: o cmap menos glifos quebrados."""
    try:
        tt = TTFont(caminho_arq, lazy=True, fontNumber=0)
        cm = frozenset(tt.getBestCmap() or {})
        tt.close()
    except Exception:
        return frozenset()
    try:
        return cm - _glifos_ruins(caminho_arq, cm)
    except Exception:
        return cm


def _glifos_ruins(caminho_arq: str, cm: frozenset[int]) -> set[int]:
    """Fontes antigas/freeware às vezes apontam 'Ç' p/ um '™', têm 'ê' em branco,
    'Ó' sem o acento ou um logotipo no lugar do '¸'. Desenha e confere:
    - letra acentuada tem que conter a letra-base e ter tinta a mais (o sinal);
    - sinal solto tem que ser pequeno perto da maiúscula."""
    f = ImageFont.truetype(caminho_arq, 64, layout_engine=ImageFont.Layout.BASIC)

    def tinta(ch: str) -> np.ndarray:
        img = Image.new("L", (220, 220), 0)
        ImageDraw.Draw(img).text((70, 60), ch, font=f, fill=255)
        return np.array(img) > 100

    k3, k5 = np.ones((3, 3), np.uint8), np.ones((5, 5), np.uint8)
    ruins: set[int] = set()
    bases: dict[str, np.ndarray] = {}
    for cp in cm:
        c = chr(cp)
        nfd = unicodedata.normalize("NFD", c)
        if len(nfd) < 2 or not nfd[0].isalpha() or ord(nfd[0]) not in cm or cp > 0x24F and cp < 0x1E00:
            continue
        if nfd[0] in "ijIJ":  # acento cai onde ficava o pingo: só confere se não está em branco
            if not tinta(c).any():
                ruins.add(cp)
            continue
        if nfd[0] not in bases:
            bases[nfd[0]] = tinta(nfd[0])
        B, C = bases[nfd[0]], tinta(c)
        nb = max(1, int(B.sum()))
        if not C.any():
            ruins.add(cp)
            continue
        # corpo da letra-base (sem o pingo do i/j, que some no í) tem que estar lá
        ys = np.nonzero(B.any(axis=1))[0]
        corpo = B.copy()
        corpo[:ys.min() + int(0.35 * (ys.max() - ys.min() + 1))] = False
        contido = (corpo & (cv2.dilate(C.astype(np.uint8), k3) > 0)).sum() / max(1, int(corpo.sum()))
        extra = (C & ~(cv2.dilate(B.astype(np.uint8), k5) > 0)).sum() / nb
        if contido < 0.75 or extra < 0.03:
            ruins.add(cp)
            continue
    H = tinta("H") if ord("H") in cm else None
    h_cap = (np.ptp(np.nonzero(H.any(axis=1))[0]) + 1) if H is not None and H.any() else 45
    for formas in MARCAS.values():
        for cp in formas:
            if cp not in cm or cp in MARCAS_ASCII:
                continue
            m = tinta(chr(cp))
            if not m.any():
                ruins.add(cp)
                continue
            ys, xs = np.nonzero(m)
            if np.ptp(ys) + 1 > 0.5 * h_cap or np.ptp(xs) + 1 > 0.9 * h_cap:
                ruins.add(cp)
    # i/j sem pingo (usados p/ montar í, ĩ...): têm que parecer o i/j
    for sem, com in ((0x131, "i"), (0x237, "j")):
        if sem in cm and ord(com) in cm:
            a, b = tinta(chr(sem)), tinta(com)
            if not a.any() or not b.any():
                ruins.add(sem)
                continue
            ya, yb = np.nonzero(a.any(axis=1))[0], np.nonzero(b.any(axis=1))[0]
            if np.ptp(ya) > 1.1 * np.ptp(yb) or a.sum() > 1.2 * b.sum():
                ruins.add(sem)
    return ruins


def cmap(nome: str) -> frozenset[int]:
    return _cmap_caminho(caminho(nome))


def _faltando_cm(cm: frozenset[int], texto: str) -> set[str]:
    texto = unicodedata.normalize("NFC", texto)
    return {c for c in texto if not c.isspace() and ord(c) not in cm}


def faltando(nome: str, texto: str) -> set[str]:
    """Caracteres (visíveis) do texto que a fonte (nome do registro) não tem."""
    return _faltando_cm(cmap(nome), texto)


def faltando_arquivo(caminho_arq: str, texto: str) -> set[str]:
    """Igual a faltando(), recebendo o caminho do arquivo."""
    return _faltando_cm(_cmap_caminho(caminho_arq), texto)


# acentos compostos: letra-base da própria fonte + sinal (da fonte ou de uma reserva)
# combinante → formas do sinal solto, da melhor p/ a pior (as ASCII ^ ~ ` são grandes)
MARCAS: dict[int, tuple[int, ...]] = {
    0x301: (0xB4, 0x2CA, 0x301),          # agudo
    0x300: (0x2CB, 0x300, 0x60),          # grave
    0x302: (0x2C6, 0x302, 0x5E),          # circunflexo
    0x303: (0x2DC, 0x303, 0x7E),          # til
    0x308: (0xA8, 0x308),                 # trema
    0x327: (0xB8, 0x327),                 # cedilha
    0x30A: (0x2DA, 0x30A),                # anel
    0x30C: (0x2C7, 0x30C),                # háček
}
MARCAS_ASCII = {0x5E, 0x7E, 0x60}


def cmap_arquivo(caminho_arq: str) -> frozenset[int]:
    return _cmap_caminho(caminho_arq)


def decompor(c: str) -> tuple[str, tuple[int, ...]] | None:
    """'ã' → ('a', (0x303,)); None se não for letra + sinais conhecidos."""
    nfd = unicodedata.normalize("NFD", c)
    if len(nfd) < 2 or not nfd[0].isalpha():
        return None
    marcas = tuple(ord(m) for m in nfd[1:])
    if any(m not in MARCAS for m in marcas):
        return None
    return nfd[0], marcas


def forma_marca(cm: frozenset[int], marca: int, ascii_ok: bool = True) -> int | None:
    for f in MARCAS[marca]:
        if f in cm and (ascii_ok or f not in MARCAS_ASCII):
            return f
    return None


@lru_cache(maxsize=1)
def _nome_por_caminho() -> dict[str, str]:
    return {inf["caminho"]: n for n, inf in registro().items()}


@lru_cache(maxsize=512)
def reserva_marca(caminho_arq: str, marca: int) -> str | None:
    """Fonte instalada com o sinal de verdade e traço mais parecido (espessura)."""
    ps = perfis()
    reg = registro()
    nome = _nome_por_caminho().get(caminho_arq)
    inf0 = reg.get(nome, {})
    esp = ps.get(nome, {}).get("alta", {}).get("esp_rel", 0.15) if nome else 0.15
    # prefere: mesma família > mesma inclinação (reto/itálico) > traço de espessura parecida
    cands = [(_chave_familia(inf["familia"]) != _chave_familia(inf0.get("familia", "")),
              inf["italico"] != inf0.get("italico", False),
              abs(ps.get(n, {}).get("alta", {}).get("esp_rel", 0.15) - esp), n)
             for n, inf in reg.items()
             if inf["caminho"] != caminho_arq and forma_marca(cmap(n), marca, ascii_ok=False)]
    return caminho(min(cands)[-1]) if cands else None


@lru_cache(maxsize=8192)
def compoe(caminho_arq: str, c: str) -> bool:
    """A fonte não tem o caractere, mas dá p/ montar com a letra-base + sinal."""
    d = decompor(c)
    if d is None:
        return False
    cm = _cmap_caminho(caminho_arq)
    base = d[0]
    if ord(base) not in cm:
        return False
    return all(forma_marca(cm, m) or reserva_marca(caminho_arq, m) for m in d[1])


def _irreparaveis_arq(caminho_arq: str, texto: str) -> set[str]:
    cm = _cmap_caminho(caminho_arq)
    out = set()
    for c in _faltando_cm(cm, texto):
        troca = EQUIVALENTES.get(c)
        if troca is not None and all(ord(x) in cm or x.isspace() for x in troca):
            continue
        if compoe(caminho_arq, c):
            continue
        if not (c.isalnum() or decompor(c)):  # pontuação/símbolo: some sem dano
            continue
        out.add(c)
    return out


def irreparaveis(nome: str, texto: str) -> set[str]:
    """Letras que a fonte não tem nem consegue montar (essas excluem a fonte)."""
    return _irreparaveis_arq(caminho(nome), texto)


def irreparaveis_arquivo(caminho_arq: str, texto: str) -> set[str]:
    return _irreparaveis_arq(caminho_arq, texto)


@lru_cache(maxsize=16384)
def para_medida(caminho_arq: str, texto: str) -> str:
    """Texto p/ medir largura: letra montada mede como a letra-base."""
    cm = _cmap_caminho(caminho_arq)
    if all(ord(c) in cm for c in texto):
        return texto
    return "".join(decompor(c)[0] if ord(c) not in cm and compoe(caminho_arq, c) else c for c in texto)


def cobre(nome: str, texto: str) -> bool:
    """Só exclui a fonte se faltar letra que não dá p/ montar."""
    return not irreparaveis(nome, texto)


def substituir_faltantes(texto: str, nome: str) -> str:
    """Troca o que a fonte não tem por um equivalente ("“" → '"'). Letra acentuada
    que a fonte não tem mas dá p/ montar fica (o desenho monta); senão vira a base."""
    texto = unicodedata.normalize("NFC", texto)
    falta = faltando(nome, texto)
    if not falta:
        return texto
    cm = cmap(nome)
    arq = caminho(nome)
    out = []
    for c in texto:
        if c not in falta:
            out.append(c)
            continue
        troca = EQUIVALENTES.get(c)
        if troca is not None and all(ord(x) in cm or x.isspace() for x in troca):
            out.append(troca)
            continue
        if compoe(arq, c):
            out.append(c)
            continue
        base = "".join(x for x in unicodedata.normalize("NFD", c) if not unicodedata.combining(x))
        if base and base != c and all(ord(x) in cm for x in base):
            out.append(base)
        # senão: some (melhor que um quadrado vazio)
    return "".join(out)


# ---------------------------------------------------------------- medidas

def medir(mask: np.ndarray, linhas: list[list[int]], n_chars: int) -> dict:
    """Métricas da tinta (mask uint8 0/255), relativas à altura da tinta."""
    h, w = mask.shape
    alts, largs = [], []
    for l in linhas:
        x1, y1, x2, y2 = max(0, l[0]), max(0, l[1]), min(w, l[2]), min(h, l[3])
        sub = mask[y1:y2, x1:x2] > 0
        if not sub.any():
            continue
        ys = np.nonzero(sub.any(axis=1))[0]
        xs = np.nonzero(sub.any(axis=0))[0]
        alts.append(ys[-1] - ys[0] + 1)
        largs.append(xs[-1] - xs[0] + 1)
    alt = float(np.median(alts)) if alts else 1.0
    m = (mask > 0).astype(np.uint8)
    dist = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    esp = float(np.percentile(dist[dist > 0], 90)) * 2 if (dist > 0).any() else 1.0
    crista = (dist > 0) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3) & (dist >= 1.5)
    vals = dist[crista]
    var_traco = float(vals.std() / vals.mean()) if len(vals) > 10 else 0.0
    caixas = [l for l in linhas]
    if caixas:
        bx1 = max(0, min(l[0] for l in caixas)); by1 = max(0, min(l[1] for l in caixas))
        bx2 = min(w, max(l[2] for l in caixas)); by2 = min(h, max(l[3] for l in caixas))
        recorte = m[by1:by2, bx1:bx2] * 255
    else:
        recorte = m * 255
    return {
        "alt_tinta": round(alt, 1),
        "esp_rel": round(esp / alt, 3),
        "larg_rel": round(sum(largs) / max(1, n_chars) / alt, 3),
        "var_traco": round(var_traco, 3),
        "incl": inclinacao(recorte.astype(np.uint8)),
    }


def inclinacao(mask: np.ndarray) -> float:
    """Inclinação (dx/dy) que deixa as hastes mais verticais. >0 = itálico."""
    h, w = mask.shape
    if h < 8 or w < 8:
        return 0.0
    melhor, melhor_s = 0.0, -1.0
    for s in np.linspace(-0.4, 0.4, 33):
        M = np.float32([[1, s, -s * h / 2], [0, 1, 0]])
        col = cv2.warpAffine(mask, M, (w, h)).sum(axis=0).astype(np.float64)
        nit = float((col ** 2).sum())
        if nit > melhor_s:
            melhor, melhor_s = float(s), nit
    return round(melhor, 2)


def _perfil(nome: str, tamanho: int = 100) -> dict:
    arq = caminho(nome)
    fonte = ImageFont.truetype(arq, tamanho)
    out = {}
    for chave, txt in (("alta", AMOSTRA_ALTA), ("mista", AMOSTRA_MISTA)):
        img = Image.new("L", (tamanho * 30, tamanho * 3), 0)
        ImageDraw.Draw(img).text((tamanho // 2, tamanho // 2), txt, font=fonte, fill=255)
        arr = np.array(img)
        arr = (arr > 127).astype(np.uint8) * 255
        ys, xs = np.nonzero(arr)
        caixa = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        out[chave] = medir(arr, [caixa], len(txt.replace(" ", "")))
    if tamanho != 100:
        return out
    cm = cmap(nome)
    out["idiomas"] = [i for i, cs in CHARS_IDIOMA.items() if all(ord(c) in cm for c in cs)]
    return out


@lru_cache(maxsize=1)
def perfis() -> dict:
    """Perfis de todas as fontes instaladas (cache em disco, refeito se o arquivo mudou)."""
    reg = registro()
    try:
        cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    except (OSError, ValueError):
        cache = {}
    mudou = False
    for n, inf in reg.items():
        assin = _assinatura(Path(inf["caminho"]))
        p = cache.get(n)
        # cache antigo (sem "_arq") é aceito uma vez e ganha a assinatura
        if p is not None and p.get("_arq", assin) == assin and "idiomas" in p:
            if "_arq" not in p:
                p["_arq"] = assin
                mudou = True
            continue
        try:
            cache[n] = _perfil(n) | {"_arq": assin}
            mudou = True
        except Exception as e:  # fonte quebrada: ignora
            print(f"[fontes] não consegui medir {n}: {e}", file=sys.stderr)
    for n in [n for n in cache if n not in reg]:  # fonte apagada
        del cache[n]
        mudou = True
    if mudou:
        try:
            CACHE.write_text(json.dumps(cache, indent=1))
        except OSError:
            pass
    return cache


def escolher(categoria: str, medidas: dict, caixa_alta: bool, idioma: str = "pt-BR",
             texto: str = "", negrito: bool | None = None, italico: bool | None = None,
             ) -> tuple[str, dict]:
    """Fonte da categoria mais parecida com as medidas do original.

    texto: tudo o que vai ser escrito com ela (só usa fontes que têm todos os
    caracteres; se nenhuma da categoria tiver, procura nas outras categorias).
    negrito/italico: estilo do grupo → usa a variante certa da família.
    """
    ps = perfis()
    chave = "alta" if caixa_alta else "mista"
    texto = unicodedata.normalize("NFC", texto.upper() if caixa_alta else texto)

    def com_variante(nomes):
        out = []
        for n in nomes:
            if negrito is not None and italico is not None:
                n = variante_proxima(n, negrito, italico)
            if n in ps and n not in out:
                out.append(n)
        return out

    def idioma_ok(n):  # acento que dá p/ montar não exclui; só letra-base faltando
        return idioma not in CHARS_IDIOMA or cobre(n, CHARS_IDIOMA[idioma])

    # categoria sem nenhuma fonte instalada (ex.: fontes de scan que não vêm no
    # repositório) → fontes livres de "reserva", nunca uma de terror/pincel por acaso
    principais = (com_variante(CATEGORIAS.get(categoria) or CATEGORIAS["fala"])
                  or com_variante(CATEGORIAS.get("reserva", [])))
    outras = com_variante([n for c in ["fala"] + list(CATEGORIAS) if c != categoria
                           for n in CATEGORIAS.get(c, [])])
    cands = ([n for n in principais if idioma_ok(n) and cobre(n, texto)]
             or [n for n in outras if idioma_ok(n) and cobre(n, texto)]
             or [n for n in principais if idioma_ok(n)]
             or principais or com_variante(CATEGORIAS["fala"][:1]))

    # mede cada candidata no mesmo tamanho de letra do original (métricas dependem da escala)
    alvo = medidas["alt_tinta"]

    def no_tamanho(n):
        t = max(8, int(round(100 * alvo / max(1.0, ps[n][chave]["alt_tinta"]))))
        return _perfil_cache(n, t)[chave]

    def dist(n):
        p = no_tamanho(n)
        return (3 * abs(p["esp_rel"] - medidas["esp_rel"]) / 0.05
                + 2 * abs(p["larg_rel"] - medidas["larg_rel"]) / 0.1
                + 2 * abs(p["var_traco"] - medidas["var_traco"]) / 0.05
                + 1.5 * abs(inclinacao_fonte(n) - medidas["incl"]) / 0.1)

    melhor = min(cands, key=dist)
    return melhor, no_tamanho(melhor)


@lru_cache(maxsize=4096)
def _perfil_cache(nome: str, tamanho: int) -> dict:
    return _perfil(nome, tamanho)


def caminho(nome: str) -> str:
    inf = registro().get(nome)
    if inf:
        return inf["caminho"]
    for ext in (".ttf", ".otf", ".TTF", ".OTF"):  # arquivo novo depois de carregar
        if (PASTA / f"{nome}{ext}").exists():
            return str(PASTA / f"{nome}{ext}")
    raise FileNotFoundError(nome)


def variantes_enfase(nome: str) -> dict[tuple[bool, bool], tuple[str, bool, bool]]:
    """Para (negrito, itálico) da ênfase: (arquivo, negrito_falso, itálico_falso).

    Convenção de letreiro: ênfase forte (**...**) = negrito-ITÁLICO da família;
    *...* = itálico. Usa a variante de verdade quando existe; senão o desenho
    imita (negrito = contorno extra da cor da letra; itálico = cisalhamento).
    """
    reg = registro()
    inf = reg[nome]
    nb0, ni0 = inf["negrito"], inf["italico"]
    out = {(False, False): (inf["caminho"], False, False)}
    for b, i in ((False, True), (True, False), (True, True)):
        qb, qi = b or nb0, i or b or ni0  # ** também inclina
        v = variante(nome, qb, qi)
        if v and v != nome:
            out[(b, i)] = (reg[v]["caminho"], False, False)
            continue
        vb = variante(nome, qb, ni0) if qb != nb0 else None   # só o negrito existe
        if vb and vb != nome:
            out[(b, i)] = (reg[vb]["caminho"], False, qi != ni0)
            continue
        vi = variante(nome, nb0, qi) if qi != ni0 else None   # só o itálico existe
        if vi and vi != nome:
            out[(b, i)] = (reg[vi]["caminho"], b, False)
            continue
        out[(b, i)] = (inf["caminho"], b, qi != ni0)
    if nb0:  # fonte já negrita (ex.: texto de grito): ênfase ganha negrito extra imitado
        for chave in ((True, False), (True, True)):
            arq, _, fi = out[chave]
            out[chave] = (arq, True, fi)
    return out


def variante_peso(nome: str, peso: str) -> tuple[str, bool]:
    """Fonte da família p/ o peso do texto: 'regular', 'italico' ou 'negrito-italico'.
    Retorna (nome, precisa_italico_falso). Negrito puro só se não houver negrito-itálico."""
    reg = registro()
    if peso == "regular":
        v = variante(nome, False, False) or variante(nome, True, False) or nome
        return v, False
    if peso == "italico":
        v = variante(nome, False, True)
        if v:
            return v, False
        v = variante(nome, False, False) or nome
        return v, not reg[v]["italico"]
    v = variante(nome, True, True)
    if v:
        return v, False
    v = variante(nome, True, False) or variante(nome, False, True) or nome
    return v, not reg[v]["italico"]
