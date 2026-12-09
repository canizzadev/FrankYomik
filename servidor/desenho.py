"""Etapa 2c-3: escreve a tradução dentro do balão.

- Área útil do balão (da limpeza) encolhida por uma margem interna (respiro).
- Cada linha usa a largura que o balão tem naquela altura (acompanha a forma).
- Começa no tamanho da letra original e diminui até tudo caber.
- Cor, contorno, inclinação e espaçamento entre letras copiados do original.
- Ênfase do tradutor: **negrito** / *itálico* / ***os dois*** viram variante da
  família (se existir) ou negrito/itálico imitado. Os asteriscos nunca são desenhados.
- Palavra comprida que não cabe: hifenização pelo dicionário do idioma (pyphen),
  só se o resultado sem hífen ficar pequeno demais.
- Texto inclinado no original (ângulo do bloco): o layout é feito "de pé" e o
  desenho é girado em volta do centro do bloco.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import fontes

MIN_REL = 0.45      # menor fonte = 45% do tamanho original
ENTRELINHA = 1.12
LIMIAR_HIFEN = 0.72   # sem hífen a letra ficou < 72% do original → tenta com hífen
GANHO_HIFEN = 1.08    # com hífen só ganha se a letra ficar ≥ 8% maior
MIN_LETRAS_HIFEN = 7  # só hifeniza palavra com 7+ letras...
MIN_LADO_HIFEN = 3    # ...deixando 3+ letras de cada lado
INCL_FALSA = 0.2      # itálico imitado (cisalhamento) quando a família não tem itálico
IDIOMAS_SEM_ESPACO = ("zh", "ja")  # quebra em qualquer caractere, sem hífen

_MARCA = re.compile(r"(\*{1,3})(?!\s)(.+?)(?<!\s)\1", re.S)


# ---------------------------------------------------------------- ênfase

def texto_puro(t: str) -> str:
    """Sem os asteriscos de ênfase."""
    return t.replace("*", "")


@lru_cache(maxsize=8192)
def _segmentos(t: str) -> tuple[tuple[str, bool, bool], ...]:
    """'a **b** *c*' → (('a ', F, F), ('b', T, F), (' ', F, F), ('c', F, T))."""
    out, pos = [], 0
    for m in _MARCA.finditer(t):
        if m.start() > pos:
            out.append((t[pos:m.start()], False, False))
        n = len(m.group(1))
        out.append((m.group(2), n >= 2, n in (1, 3)))
        pos = m.end()
    if pos < len(t):
        out.append((t[pos:], False, False))
    return tuple((texto_puro(s), b, i) for s, b, i in out if texto_puro(s))


def _letras(t: str) -> list[tuple[str, bool, bool]]:
    return [(c, b, i) for s, b, i in _segmentos(t) for c in s]


def _montar(letras: list[tuple[str, bool, bool]]) -> str:
    """Inverso de _letras: volta a texto com marcas (uma marca por trecho)."""
    out, k = [], 0
    while k < len(letras):
        _, b, i = letras[k]
        j = k
        while j < len(letras) and letras[j][1:] == (b, i):
            j += 1
        trecho = "".join(c for c, _, _ in letras[k:j])
        m = "***" if b and i else "**" if b else "*" if i else ""
        out.append(f"{m}{trecho}{m}")
        k = j
    return "".join(out)


def _palavras(t: str) -> list[str]:
    """Divide em palavras; a marca de ênfase é fechada/reaberta em cada palavra."""
    palavras, atual = [], []
    for item in _letras(t):
        if item[0].isspace():
            if atual:
                palavras.append(_montar(atual))
                atual = []
        else:
            atual.append(item)
    if atual:
        palavras.append(_montar(atual))
    return palavras


# ---------------------------------------------------------------- hifenização

def _sem_espaco(idioma: str) -> bool:
    return idioma.split("-")[0].lower() in IDIOMAS_SEM_ESPACO


@lru_cache(maxsize=16)
def _dicionario(idioma: str):
    if not idioma or _sem_espaco(idioma) or idioma.split("-")[0].lower() == "ko":
        return None
    try:
        import pyphen
        lang = pyphen.language_fallback(idioma.replace("-", "_"))
        return pyphen.Pyphen(lang=lang, left=MIN_LADO_HIFEN, right=MIN_LADO_HIFEN) if lang else None
    except Exception:
        return None


@lru_cache(maxsize=4096)
def _cortes_hifen(palavra: str, idioma: str) -> tuple[tuple[str, str], ...]:
    """Pontos de quebra da palavra (esquerda com hífen, direita), maior esquerda primeiro."""
    letras = _letras(palavra)
    puro = "".join(c for c, _, _ in letras)
    if _sem_espaco(idioma):  # CJK: quebra em qualquer lugar, sem hífen
        return tuple((_montar(letras[:k]), _montar(letras[k:])) for k in range(len(letras) - 1, 0, -1))
    dic = _dicionario(idioma)
    if dic is None:
        return ()
    m = re.match(r"^(\W*)(.*?)(\W*)$", puro, re.S)
    ini, nucleo = len(m.group(1)), m.group(2)
    if sum(c.isalpha() for c in nucleo) < MIN_LETRAS_HIFEN:
        return ()
    pontos: set[tuple[int, bool]] = set()  # (posição no texto puro, precisa de hífen)
    base = 0
    for parte in re.split(r"(-)", nucleo):  # palavra composta: respeita o hífen dela
        if parte == "-":
            pontos.add((ini + base + 1, False))
        elif sum(c.isalpha() for c in parte) >= 2 * MIN_LADO_HIFEN:
            pontos |= {(ini + base + p, True) for p in dic.positions(parte)}
        base += len(parte)
    out = []
    for pos, hifen in sorted(pontos, reverse=True):
        esq, dir_ = letras[:pos], letras[pos:]
        if (sum(c.isalpha() for c, _, _ in esq) < MIN_LADO_HIFEN
                or sum(c.isalpha() for c, _, _ in dir_) < MIN_LADO_HIFEN):
            continue
        if hifen:
            esq = esq + [("-",) + esq[-1][1:]]
        out.append((_montar(esq), _montar(dir_)))
    return tuple(out)


# ---------------------------------------------------------------- medidas

class _Fontes:
    """Fontes de um tamanho: normal + variantes de ênfase (reais ou imitadas)."""

    def __init__(self, variantes: dict, tamanho: int):
        self.tamanho = tamanho
        self.extra = max(1, round(tamanho * 0.028))  # negrito imitado: contorno da cor da letra
        self._v = variantes
        self._base = variantes[(False, False)][0]
        self._objs: dict[str, ImageFont.FreeTypeFont] = {}

    def obj(self, arq: str) -> ImageFont.FreeTypeFont:
        f = self._objs.get(arq)
        if f is None:
            f = self._objs[arq] = ImageFont.truetype(arq, self.tamanho)
        return f

    def de(self, trecho: str, b: bool, i: bool) -> tuple[ImageFont.FreeTypeFont, bool, bool]:
        arq, fb, fi = self._v[(b, i)]
        if arq != self._base and fontes.irreparaveis_arquivo(arq, trecho):
            arq, fb, fi = self._base, b, i  # variante sem alguma letra → imita na normal
        return self.obj(arq), fb, fi

    @property
    def base(self) -> ImageFont.FreeTypeFont:
        return self.obj(self._base)


def _largura(fs: _Fontes, txt: str, track: float, stroke: int) -> float:
    total, n, negrito = 0.0, 0, False
    for seg, b, i in _segmentos(txt):
        if b or i:
            f, fb, _ = fs.de(seg, b, i)
        else:
            f, fb = fs.base, False
        total += f.getlength(fontes.para_medida(f.path, seg)) + track * len(seg) + (fs.extra * len(seg) if fb else 0)
        n += len(seg)
        negrito |= fb
    if n == 0:
        return 0.0
    return total - track + 2 * stroke + (2 * fs.extra if negrito else 0)


# ---------------------------------------------------------------- quebra de linha

def _quebrar(palavras: list[str], larguras: list[float], medir, cortes=None) -> list[str] | None:
    palavras = list(palavras)
    linhas, i = [], 0
    for W in larguras:
        if i >= len(palavras):
            break
        atual = palavras[i]
        if medir(atual) > W:
            # palavra sozinha não cabe: hifeniza (se permitido)
            par = next(((e, d) for e, d in (cortes(atual) if cortes else ()) if medir(e) <= W), None)
            if par is None:
                return None
            linhas.append(par[0])
            palavras[i] = par[1]
            continue
        i += 1
        while i < len(palavras) and medir(atual + " " + palavras[i]) <= W:
            atual += " " + palavras[i]
            i += 1
        linhas.append(atual)
    return linhas if i >= len(palavras) else None


def _quebrar_n(palavras: list[str], larguras: list[float], medir, cortes=None) -> list[str] | None:
    """Quebra em exatamente len(larguras) linhas, o mais equilibrado possível."""
    n = len(larguras)
    for f in np.linspace(0.3, 1.0, 15):
        r = _quebrar(palavras, [W * f for W in larguras], medir, cortes)
        if r is not None and len(r) == n:
            return r
    return None


def _hifenizar(palavras: list[str], max_chars: int) -> list[str]:
    """Último recurso (idioma sem dicionário): corta a cada max_chars."""
    out = []
    for p in palavras:
        letras = _letras(p)
        while len(letras) > max_chars:
            out.append(_montar(letras[:max_chars - 1] + [("-",) + letras[max_chars - 2][1:]]))
            letras = letras[max_chars - 1:]
        out.append(_montar(letras))
    return out


# ---------------------------------------------------------------- layout

def _girar_mascara(util: np.ndarray, centro: tuple, angulo: float) -> np.ndarray:
    """Gira a área útil p/ o referencial "de pé" do texto (ângulo em graus, anti-horário)."""
    h, w = util.shape
    ys, xs = np.nonzero(util)
    if len(xs) == 0:
        return util
    cx, cy = centro
    r = int(np.ceil(max(np.hypot(x - cx, y - cy) for x in (xs.min(), xs.max()) for y in (ys.min(), ys.max())))) + 2
    x1, y1 = max(0, int(cx) - r), max(0, int(cy) - r)
    x2, y2 = min(w, int(cx) + r + 1), min(h, int(cy) + r + 1)
    # cv2: ângulo positivo = anti-horário na tela; p/ "desgirar" usa o oposto
    M = cv2.getRotationMatrix2D((cx - x1, cy - y1), -angulo, 1.0)
    out = np.zeros_like(util)
    out[y1:y2, x1:x2] = cv2.warpAffine(util[y1:y2, x1:x2], M, (x2 - x1, y2 - y1),
                                       flags=cv2.INTER_NEAREST, borderValue=0)
    return out


def _caixa_de_pe(util_rot: np.ndarray, tinta: np.ndarray, centro: tuple, angulo: float) -> np.ndarray:
    """Texto solto girado: área = caixa da tinta original "de pé" (com folga),
    senão as linhas ficam escalonadas seguindo a caixa torta."""
    t = _girar_mascara(tinta, centro, angulo)
    ys, xs = np.nonzero(t)
    if len(xs) < 20:
        return util_rot
    x1, y1, x2, y2 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    bw, bh = x2 - x1, y2 - y1
    h, w = util_rot.shape
    caixa = np.zeros_like(util_rot)
    caixa[max(0, y1 - int(bh * 0.30)):min(h, y2 + int(bh * 0.30)),
          max(0, x1 - int(bw * 0.15)):min(w, x2 + int(bw * 0.15))] = 255
    junto = cv2.bitwise_and(util_rot, caixa)
    return junto if (junto > 0).sum() >= 0.5 * (caixa > 0).sum() else util_rot


def layout(util: np.ndarray, texto: str, estilo: dict, n_original: int = 0, centro: tuple | None = None,
           idioma: str = "pt-BR", angulo: float = 0.0, tinta: np.ndarray | None = None) -> dict | None:
    """Tenta com a margem cheia; se não couber, reduz a margem aos poucos.

    angulo: giro do bloco original (graus, anti-horário); tinta: máscara das
    letras originais (texto solto girado usa a caixa dela "de pé")."""
    if angulo and centro is not None:
        util = _girar_mascara(util, centro, angulo)
        if tinta is not None:
            util = _caixa_de_pe(util, tinta, centro, angulo)
    for fator in (1.0, 0.6, 0.3):
        plano = _layout(util, texto, estilo, n_original, fator, centro, idioma)
        if plano is not None:
            plano["margem"] = fator
            if angulo and centro is not None:
                plano["angulo"] = float(angulo)
                plano["pivo"] = (float(centro[0]), float(centro[1]))
            return plano
    return None


def _layout(util: np.ndarray, texto: str, estilo: dict, n_original: int, fator_pad: float,
            centro: tuple | None = None, idioma: str = "pt-BR") -> dict | None:
    """Acha tamanho de fonte e linhas que cabem. Retorna plano de desenho."""
    ys, xs = np.nonzero(util)
    if len(xs) == 0:
        return None
    bx1, by1, bx2, by2 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
    bw, bh = bx2 - bx1, by2 - by1
    pad = max(3, int(fator_pad * max(0.11 * min(bw, bh), 0.45 * estilo["medidas"]["alt_tinta"])))
    sub = (util[by1:by2, bx1:bx2] > 0).astype(np.uint8)
    dist = cv2.distanceTransform(np.pad(sub, 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
    inner = dist >= pad
    if not inner.any():
        inner = dist >= max(1, pad // 3)
    iy, ix = np.nonzero(inner)
    cx = int(np.median(ix))
    cy = float((iy.min() + iy.max()) / 2)
    if centro is not None:
        # o letrista já centralizou o texto original no balão: usa o mesmo centro
        # (resolve balões encostados/aninhados, onde a área livre engana)
        cx = int(np.clip(round(centro[0] - bx1), ix.min(), ix.max()))
        cy = float(np.clip(centro[1] - by1, iy.min(), iy.max()))

    nome = estilo["fonte"]
    chave = "alta" if estilo["caixa_alta"] else "mista"
    p100 = fontes.perfis()[nome][chave]
    med = estilo["medidas"]
    s0 = max(10, int(round(100 * med["alt_tinta"] / max(1.0, p100["alt_tinta"]))))
    # espaçamento: diferença entre largura por letra do original e da fonte
    track_rel = float(np.clip(0.5 * (med["larg_rel"] - p100["larg_rel"]), -0.06, 0.06))
    if estilo.get("k") is not None:  # decidido pelo estilo (peso travado da série)
        k = float(estilo["k"])
    else:  # imita a inclinação medida (clima/efeito)
        k = float(np.clip(med["incl"] - fontes.inclinacao_fonte(nome), -0.05, 0.3))
    variantes = fontes.variantes_enfase(nome)
    if estilo["caixa_alta"]:
        texto = texto.upper()
    # caractere que a fonte não tem ("“", "…", acento raro) vira equivalente
    texto = fontes.substituir_faltantes(unicodedata.normalize("NFC", texto), nome)
    palavras = _palavras(texto)
    if not palavras:
        return None
    altura_livre = (iy.max() - iy.min()) + 1

    def tentar(ws: list[str], cortes) -> dict | None:
        opcoes: list[dict] = []
        s = s0
        while s >= max(8, int(s0 * MIN_REL)):
            fs = _Fontes(variantes, s)
            ink = med["alt_tinta"] * s / s0
            track = track_rel * ink
            stroke = max(1, round(s * 0.07)) if estilo.get("contorno") else 0
            lh = s * ENTRELINHA
            medidas: dict[str, float] = {}

            def medir(t: str) -> float:
                v = medidas.get(t)
                if v is None:
                    v = medidas[t] = _largura(fs, t, track, stroke)
                return v

            for n in range(1, 25):
                bloco = n * lh
                if bloco > altura_livre:
                    break
                topo = cy - bloco / 2
                topo = max(float(iy.min()), min(topo, float(iy.max() + 1) - bloco))  # não sai da área
                larguras, spans = [], []
                ok = True
                for i in range(n):
                    y1 = int(topo + i * lh)
                    sp = _spans(inner, y1, int(y1 + lh), cx)
                    if sp is None:
                        ok = False
                        break
                    spans.append(sp)
                    larguras.append(sp[1] - sp[0] - abs(k) * lh)
                if not ok:
                    continue
                linhas = _quebrar_n(ws, larguras, medir, cortes)
                if linhas is not None and len(linhas) == n:
                    opcoes.append({"variantes": variantes, "fonte": variantes[(False, False)][0],
                                   "tamanho": s, "track": track, "stroke": stroke,
                                   "linhas": linhas, "spans": spans, "topo": topo, "lh": lh, "k": k,
                                   "cy": cy, "origem": (int(bx1), int(by1)), "caixa": (int(bw), int(bh))})
            if opcoes and s < opcoes[0]["tamanho"] * 0.88:
                break
            s = int(s * 0.94) if s > 20 else s - 1
        if not opcoes:
            return None
        # entre os tamanhos até 12% menores que o maior possível, prefere o
        # número de linhas mais parecido com o original (mesma "forma" do texto)
        maior = opcoes[0]["tamanho"]
        boas = [o for o in opcoes if o["tamanho"] >= maior * 0.88]
        alvo = n_original or len(boas[0]["linhas"])
        return min(boas, key=lambda o: (abs(len(o["linhas"]) - alvo), -o["tamanho"]))

    sem = tentar(palavras, None)
    if sem is not None and sem["tamanho"] >= LIMIAR_HIFEN * s0:
        return sem
    # palavra comprida demais / letra pequena demais: tenta hifenizar
    tem_dic = _dicionario(idioma) is not None or _sem_espaco(idioma)
    if tem_dic:
        com = tentar(palavras, lambda p: _cortes_hifen(p, idioma))
        if com is not None and (sem is None or com["tamanho"] >= sem["tamanho"] * GANHO_HIFEN):
            com["hifen"] = True
            return com
    if sem is not None:
        return sem
    if not tem_dic:  # idioma sem dicionário: corte bruto como último recurso
        return tentar(_hifenizar(palavras, 7), None)
    return None


def _spans(inner: np.ndarray, y1: int, y2: int, cx: int) -> tuple[int, int] | None:
    """Intervalo horizontal livre comum às linhas y1..y2, em volta de cx."""
    esq, dir_ = -10**9, 10**9
    h, w = inner.shape
    for y in range(max(0, y1), min(h, y2)):
        row = inner[y]
        if not row[cx]:
            # procura o trecho livre mais próximo do centro
            livres = np.nonzero(row)[0]
            if len(livres) == 0:
                return None
            c = livres[np.argmin(np.abs(livres - cx))]
        else:
            c = cx
        l = c
        while l > 0 and row[l - 1]:
            l -= 1
        r = c
        while r < w - 1 and row[r + 1]:
            r += 1
        esq, dir_ = max(esq, l), min(dir_, r)
        if dir_ <= esq:
            return None
    if y2 <= y1:
        return None
    return esq, dir_


# ---------------------------------------------------------------- desenho

def _compor(camada: Image.Image, peca: Image.Image, x: int, y: int) -> None:
    """alpha_composite aceitando posição negativa (corta a peça)."""
    cx, cy = max(0, -x), max(0, -y)
    if cx or cy:
        peca = peca.crop((cx, cy, peca.width, peca.height))
        x, y = x + cx, y + cy
    if peca.width > 0 and peca.height > 0 and x < camada.width and y < camada.height:
        camada.alpha_composite(peca, dest=(x, y))


# ---------------------------------------------------------------- acentos montados

@lru_cache(maxsize=64)
def _fonte_cache(arq: str, tamanho: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(arq, tamanho)


@lru_cache(maxsize=256)
def _altura_maiuscula(arq: str, tamanho: int) -> float:
    b = _fonte_cache(arq, tamanho).getbbox("H")
    return float(max(1, b[3] - b[1]))


def _tinta(arq: str, tamanho: int, ch: str) -> np.ndarray | None:
    """Glifo desenhado e recortado na tinta (uint8 0..255)."""
    f = ImageFont.truetype(arq, tamanho, layout_engine=ImageFont.Layout.BASIC)
    img = Image.new("L", (tamanho * 3, tamanho * 3), 0)
    ImageDraw.Draw(img).text((tamanho, tamanho), ch, font=f, fill=255)
    m = np.array(img)
    ys, xs = np.nonzero(m > 30)
    if len(xs) == 0:
        return None
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


# largura do sinal reduzido (ASCII ^ ~ ` são grandes demais), relativa à altura da maiúscula
_LARG_SINAL = {0x301: 0.30, 0x300: 0.30, 0x302: 0.42, 0x303: 0.46, 0x308: 0.40,
               0x327: 0.26, 0x30A: 0.26, 0x30C: 0.42}


@lru_cache(maxsize=2048)
def _sinal(arq: str, tamanho: int, marca: int, minuscula: bool) -> np.ndarray | None:
    """Sinal pronto p/ colar: da própria fonte (tamanho dela) ou de uma reserva
    (escalado pela altura de maiúscula da fonte atual)."""
    cm = fontes.cmap_arquivo(arq)
    h_cap = _altura_maiuscula(arq, tamanho)
    propria = fontes.forma_marca(cm, marca, ascii_ok=False)
    if propria:
        g, escala = _tinta(arq, tamanho, chr(propria)), 1.0
    else:
        res = fontes.reserva_marca(arq, marca)
        if res:
            g = _tinta(res, tamanho, chr(fontes.forma_marca(fontes.cmap_arquivo(res), marca, ascii_ok=False)))
            escala = h_cap / _altura_maiuscula(res, tamanho)
        else:
            f_ascii = fontes.forma_marca(cm, marca)
            if not f_ascii:
                return None
            g = _tinta(arq, tamanho, chr(f_ascii))
            if g is None:
                return None
            escala = _LARG_SINAL[marca] * h_cap / max(1, g.shape[1])
    if g is None:
        return None
    if minuscula and not propria:
        escala *= 0.9
    # nunca mais alto que ~35% da maiúscula (não bate na linha de cima)
    escala = min(escala, 0.35 * h_cap / max(1, g.shape[0])) if marca != 0x327 else escala
    if abs(escala - 1) > 0.03:
        g = cv2.resize(g, (max(1, round(g.shape[1] * escala)), max(1, round(g.shape[0] * escala))),
                       interpolation=cv2.INTER_AREA if escala < 1 else cv2.INTER_CUBIC)
    return g


def _sem_pingo(m: np.ndarray) -> np.ndarray:
    """'i'/'j' sem o pingo (p/ pôr acento em cima)."""
    n, rot, st, _ = cv2.connectedComponentsWithStats((m > 60).astype(np.uint8), 8)
    if n <= 2:
        return m
    comps = sorted(range(1, n), key=lambda k: st[k, cv2.CC_STAT_TOP])
    topo = comps[0]
    if st[topo, cv2.CC_STAT_AREA] < 0.5 * max(st[k, cv2.CC_STAT_AREA] for k in comps[1:]):
        m = m.copy()
        m[cv2.dilate((rot == topo).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 0
    return m


@lru_cache(maxsize=4096)
def _composto(arq: str, tamanho: int, ch: str) -> tuple[np.ndarray, int] | None:
    """Letra que a fonte não tem, montada: base da fonte + sinal(is).
    Retorna (máscara, pad): a origem do texto fica em (pad, pad) na máscara."""
    d = fontes.decompor(ch)
    if d is None:
        return None
    base, marcas = d
    f = _fonte_cache(arq, tamanho)
    cm = fontes.cmap_arquivo(arq)
    usar = {"i": "\u0131", "j": "\u0237"}.get(base)
    sem_pingo = base in "ij" and not (usar and ord(usar) in cm)
    pad = tamanho
    asc, desc = f.getmetrics()
    img = Image.new("L", (int(f.getlength(base)) + 2 * pad + tamanho, asc + desc + 2 * pad), 0)
    ImageDraw.Draw(img).text((pad, pad), usar if usar and ord(usar) in cm else base, font=f, fill=255)
    m = np.array(img)
    if sem_pingo and any(mk != 0x327 for mk in marcas):
        m = _sem_pingo(m)
    ys, xs = np.nonzero(m > 30)
    if len(xs) == 0:
        return None
    topo, fundo = ys.min(), ys.max()
    alt = fundo - topo + 1
    h_cap = _altura_maiuscula(arq, tamanho)
    # centro horizontal medido no topo/na base do glifo (acompanha o itálico)
    xt = xs[ys <= topo + max(1, alt // 4)]
    xb = xs[ys >= fundo - max(1, alt // 4)]
    cx_topo, cx_base = (xt.min() + xt.max()) / 2, (xb.min() + xb.max()) / 2
    cursor = topo
    for mk in marcas:
        g = _sinal(arq, tamanho, mk, base.islower())
        if g is None:
            continue
        gh, gw = g.shape
        if mk == 0x327:  # cedilha: embaixo, encostada
            y0, x0 = int(fundo - 0.04 * h_cap), int(round(cx_base - gw / 2))
        else:            # em cima, com um respiro (empilha se houver mais de um)
            y0 = int(cursor - max(1, 0.09 * h_cap) - gh)
            x0 = int(round(cx_topo - gw / 2))
            cursor = y0
        y1, x1 = max(0, y0), max(0, x0)
        y2, x2 = min(m.shape[0], y0 + gh), min(m.shape[1], x0 + gw)
        if y2 > y1 and x2 > x1:
            m[y1:y2, x1:x2] = np.maximum(m[y1:y2, x1:x2], g[y1 - y0:y2 - y0, x1 - x0:x2 - x0])
    return m, pad


def _letra_composta(camada, x, y, ch, fonte, cor, sw, inclinar: float, alt: float) -> bool:
    r = _composto(fonte.path, int(fonte.size), ch)
    if r is None:
        return False
    m, pad = r
    if sw > 0:  # contorno/negrito imitado: engrossa a máscara como o stroke do PIL
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * sw + 1, 2 * sw + 1)))
    peca = Image.new("RGBA", (m.shape[1], m.shape[0]), cor[:3] + (0,))
    peca.putalpha(Image.fromarray((m.astype(np.float32) * (cor[3] / 255)).astype(np.uint8)))
    if inclinar:
        meio = pad + alt / 2
        peca = peca.transform(peca.size, Image.AFFINE, (1, inclinar, -inclinar * meio, 0, 1, 0),
                              resample=Image.BICUBIC)
    _compor(camada, peca, int(round(x - pad)), int(round(y - pad)))
    return True


def _letra(camada, d, x, y, ch, fonte, cor, sw, sf, inclinar: float, alt: float) -> None:
    if ord(ch) not in fontes.cmap_arquivo(fonte.path) and fontes.compoe(fonte.path, ch):
        if _letra_composta(camada, x, y, ch, fonte, cor, sw, inclinar, alt):
            return
    if not inclinar:
        d.text((x, y), ch, font=fonte, fill=cor, stroke_width=sw, stroke_fill=sf)
        return
    # itálico imitado: desenha a letra numa peça e inclina em volta do meio da linha
    pad = int(sw + inclinar * alt + 4)
    w = int(fonte.getlength(ch) + 2 * pad + 2)
    h = int(alt + 2 * pad + 2)
    peca = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(peca).text((pad, pad), ch, font=fonte, fill=cor, stroke_width=sw, stroke_fill=sf)
    meio = pad + alt / 2
    peca = peca.transform(peca.size, Image.AFFINE, (1, inclinar, -inclinar * meio, 0, 1, 0),
                          resample=Image.BICUBIC)
    _compor(camada, peca, int(round(x - pad)), int(round(y - pad)))


def desenhar(img: Image.Image, plano: dict, estilo: dict) -> None:
    """Desenha no lugar (img RGB)."""
    bw, bh = plano["caixa"]
    ox, oy = plano["origem"]
    camada = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(camada)
    variantes = plano.get("variantes") or {(b, i): (plano["fonte"], b, i)
                                           for b in (False, True) for i in (False, True)}
    fs = _Fontes(variantes, plano["tamanho"])
    cor = tuple(estilo["cor"]) + (255,)
    contorno = tuple(estilo["contorno"]) + (255,) if estilo.get("contorno") else None
    track, stroke, lh, k, cy = plano["track"], plano["stroke"], plano["lh"], plano["k"], plano["cy"]
    asc, desc = fs.base.getmetrics()

    # posição de cada letra primeiro: o contorno vai todo por baixo do preenchimento
    letras = []
    for i, (txt, (l, r)) in enumerate(zip(plano["linhas"], plano["spans"])):
        y_l = plano["topo"] + i * lh
        meio_l = y_l + lh / 2
        tw = _largura(fs, txt, track, stroke)
        # posição antes do cisalhamento, p/ cair centrada no trecho depois dele
        x = (l + r) / 2 - tw / 2 - k * (cy - meio_l) + stroke
        y = meio_l - (asc + desc) / 2
        for seg, b, it in _segmentos(txt):
            fonte, fb, fi = fs.de(seg, b, it) if (b or it) else (fs.base, False, False)
            extra = fs.extra if fb else 0
            for ch in seg:
                letras.append((x + extra, y, ch, fonte, extra, INCL_FALSA if fi else 0.0))
                x += fonte.getlength(fontes.para_medida(fonte.path, ch)) + track + extra
    alt = asc + desc
    if contorno is not None:
        for x, y, ch, fonte, extra, inc in letras:
            _letra(camada, d, x, y, ch, fonte, contorno, stroke + extra, contorno, inc, alt)
    for x, y, ch, fonte, extra, inc in letras:
        _letra(camada, d, x, y, ch, fonte, cor, extra, cor if extra else None, inc, alt)

    if abs(k) > 0.01:
        camada = camada.transform(camada.size, Image.AFFINE, (1, k, -k * cy, 0, 1, 0),
                                  resample=Image.BICUBIC)
    ang = plano.get("angulo") or 0.0
    if abs(ang) > 0.01:
        # gira em volta do centro do bloco original (o layout foi feito "de pé")
        px, py = plano["pivo"]
        m = int(np.ceil(np.hypot(bw, bh)))
        tela = Image.new("RGBA", (bw + 2 * m, bh + 2 * m), (0, 0, 0, 0))
        tela.paste(camada, (m, m))
        tela = tela.rotate(ang, resample=Image.BICUBIC, center=(px - ox + m, py - oy + m))
        img.paste(tela, (ox - m, oy - m), tela)
        return
    img.paste(camada, (ox, oy), camada)
