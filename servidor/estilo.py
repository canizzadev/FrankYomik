"""Etapa 2c-2: identifica o estilo do texto original para imitar na tradução.

Mede a tinta das letras (cor, contorno, espessura, espaçamento, inclinação,
variação do traço, ângulo do bloco), decide a categoria (fala, pincel,
impacto, sistema, terror) e escolhe no catálogo a fonte livre com medidas
mais parecidas (e que tenha todos os caracteres da tradução).
"""
from __future__ import annotations

import cv2
import numpy as np

import fontes

LIMIAR_PINCEL = 0.30        # variação do traço: só isso já indica pincel
LIMIAR_PINCEL_COR = 0.24    # ...ou um pouco menos, se a letra for colorida (grito)
LIMIAR_IMPACTO = 0.24       # traço muito grosso p/ a altura → letra de impacto
LIMIAR_MANUSCRITO = 0.20    # caixa mista com traço irregular = letra de mão (não sistema)
ANGULO_MORTO = 3.0          # bloco girado menos que isso = reto
ANGULO_MAX = 35.0           # mais que isso não gira (provável erro de medida)


def _angulo_tinta(T: np.ndarray, caixa: list[int]) -> tuple[float, float]:
    """Ângulo do bloco pela tinta (perfil de projeção): o giro que deixa as
    linhas mais "nítidas" na soma horizontal. Retorna (graus anti-horário, ganho
    sobre o ângulo 0)."""
    h, w = T.shape
    x1, y1, x2, y2 = max(0, caixa[0]), max(0, caixa[1]), min(w, caixa[2]), min(h, caixa[3])
    sub = T[y1:y2, x1:x2]
    if sub.size == 0 or (sub > 0).sum() < 30:
        return 0.0, 1.0
    esc = min(1.0, 160 / max(sub.shape))
    if esc < 1:
        sub = cv2.resize(sub, (max(1, int(sub.shape[1] * esc)), max(1, int(sub.shape[0] * esc))),
                         interpolation=cv2.INTER_AREA)
    d = int(np.ceil(np.hypot(*sub.shape))) + 2
    tela = np.zeros((d, d), np.float32)
    oy, ox = (d - sub.shape[0]) // 2, (d - sub.shape[1]) // 2
    tela[oy:oy + sub.shape[0], ox:ox + sub.shape[1]] = sub.astype(np.float32) / 255

    def nitidez(a: float) -> float:
        M = cv2.getRotationMatrix2D((d / 2, d / 2), -a, 1.0)  # "desgira" o texto
        perfil = cv2.warpAffine(tela, M, (d, d)).sum(axis=1).astype(np.float64)
        return float((perfil ** 2).sum())

    notas = {a: nitidez(a) for a in range(-int(ANGULO_MAX), int(ANGULO_MAX) + 1)}
    melhor = max(notas, key=notas.get)
    fino = {a: nitidez(a) for a in np.arange(melhor - 0.75, melhor + 0.8, 0.25)}
    melhor = float(max(fino, key=fino.get))
    return melhor, max(fino.values()) / max(1e-6, notas[0])


def angulo_bloco(T: np.ndarray, texto: dict) -> float:
    """Ângulo (graus, anti-horário) do bloco de texto original; 0 = reto.

    Junta duas medidas independentes: o quadrilátero de cada linha do Apple
    Vision e o perfil de projeção da tinta. Só gira se as duas concordarem (ou,
    em texto solto sem linhas do OCR, se a tinta for bem clara).
    """
    linhas = texto.get("linhas") or []
    angs = texto.get("angulos") or []
    pesos, vals = [], []
    for l, a in zip(linhas, angs):
        lw, lh = l[2] - l[0], l[3] - l[1]
        if a is None or (lw < 1.5 * max(1, lh) and abs(a) < 10):
            continue  # linha curta: ângulo pouco confiável (a menos que bem girada)
        pesos.append(max(1, lw))
        vals.append(float(a))
    caixa = texto.get("bbox")
    a_t, ganho = _angulo_tinta(T, caixa) if caixa else (0.0, 1.0)
    if vals:
        ordem = np.argsort(vals)
        acum = np.cumsum(np.array(pesos)[ordem])
        a_v = vals[ordem[int(np.searchsorted(acum, acum[-1] / 2))]]  # mediana ponderada
        if abs(a_v) < ANGULO_MORTO or abs(a_v) > ANGULO_MAX + 5:
            return 0.0
        if ganho >= 1.08 and abs(a_t - a_v) <= 7:
            return round(float(np.clip((a_v + a_t) / 2, -ANGULO_MAX, ANGULO_MAX)), 1)
        return 0.0
    if texto.get("balao") is None and ganho >= 1.3 and abs(a_t) >= ANGULO_MORTO:
        return round(float(np.clip(a_t, -ANGULO_MAX, ANGULO_MAX)), 1)
    return 0.0


def _vermelho(cor) -> bool:
    r, g, b = (int(v) for v in cor)
    return r >= 140 and r > 1.8 * max(g, b, 1)


def _solidez(util: np.ndarray | None, balao) -> float:
    """Área do balão / área do fecho convexo: ~1 redondo/retângulo, < 0.95 espinhoso
    (balão de grito). Texto solto = 1."""
    if util is None or balao is None:
        return 1.0
    h, w = util.shape[:2]
    x1, y1, x2, y2 = max(0, balao[0] - 4), max(0, balao[1] - 4), min(w, balao[2] + 4), min(h, balao[3] + 4)
    sub = (util[y1:y2, x1:x2] > 0).astype(np.uint8)
    cs, _ = cv2.findContours(sub, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return 1.0
    c = max(cs, key=cv2.contourArea)
    casco = cv2.contourArea(cv2.convexHull(c))
    return round(float(cv2.contourArea(c) / casco), 3) if casco > 0 else 1.0


def _mediana(px: np.ndarray) -> list[int]:
    return [int(v) for v in np.median(px, axis=0)] if len(px) else [0, 0, 0]


def analisar(arr: np.ndarray, texto: dict, info: dict, idioma: str = "pt-BR") -> dict:
    letras = info.get("letras")
    cor_fundo = np.array(info["cor_fundo"], np.float32)
    linhas = texto.get("linhas") or [texto["bbox"]]
    h, w = arr.shape[:2]

    # tinta: pixels diferentes do fundo dentro das linhas
    T = np.zeros((h, w), np.uint8)
    for l in linhas:
        x1, y1, x2, y2 = max(0, l[0]), max(0, l[1]), min(w, l[2]), min(h, l[3])
        sub = arr[y1:y2, x1:x2].astype(np.float32)
        T[y1:y2, x1:x2] = (np.linalg.norm(sub - cor_fundo, axis=2) > 60).astype(np.uint8) * 255
    if letras is not None:
        T &= cv2.dilate(letras, np.ones((3, 3), np.uint8))

    n_chars = max(1, len(texto["texto"].replace(" ", "")))
    med = fontes.medir(T, linhas, n_chars)

    # cores: núcleo do traço = preenchimento; borda = contorno (se não for só antialias)
    dist = cv2.distanceTransform((T > 0).astype(np.uint8), cv2.DIST_L2, 3)
    esp = med["esp_rel"] * med["alt_tinta"]
    nucleo = dist >= max(1.0, esp * 0.35)
    borda = (T > 0) & (dist < max(1.0, esp * 0.2))
    preench = _mediana(arr[nucleo])
    anel = _mediana(arr[borda])
    p, a, f = (np.array(x, np.float32) for x in (preench, anel, cor_fundo))
    seg = f - p
    tpar = float(np.clip(np.dot(a - p, seg) / max(1e-6, np.dot(seg, seg)), 0, 1))
    fora_mistura = float(np.linalg.norm(a - (p + tpar * seg)))
    tem_contorno = bool(np.linalg.norm(p - a) > 90 and np.linalg.norm(a - f) > 60 and fora_mistura > 45)

    alfa = [c for c in texto["texto"] if c.isalpha()]
    # escrita sem maiúscula/minúscula (japonês, chinês, coreano...): não dá p/ usar
    # a caixa como pista, e o traço denso dos ideogramas engana as medidas de
    # pincel/impacto → trata como fala, salvo letra colorida de traço bem irregular
    sem_caixa = bool(alfa) and sum(c.lower() == c.upper() for c in alfa) / len(alfa) > 0.5
    caixa_alta = sem_caixa or (bool(alfa) and sum(c.isupper() for c in alfa) / len(alfa) > 0.9)
    colorida = (max(preench) - min(preench)) > 80
    vt = med["var_traco"]

    if sem_caixa:
        cat = "pincel" if (colorida and vt >= LIMIAR_PINCEL + 0.1) else "fala"
    elif not caixa_alta:
        cat = "sistema"
    elif vt >= LIMIAR_PINCEL or (vt >= LIMIAR_PINCEL_COR and colorida):
        cat = "pincel"
    elif med["esp_rel"] >= LIMIAR_IMPACTO:
        cat = "impacto"
    else:
        cat = "fala"

    if not caixa_alta:  # caixa mista: janela de sistema (limpa) ou letra de mão
        cat = "manuscrito" if (vt >= LIMIAR_MANUSCRITO or med["incl"] >= 0.15) else "sistema"
    elif cat == "pincel" and _vermelho(preench):
        cat = "terror"

    return {
        "categoria": cat,
        "cor": preench,
        "contorno": anel if tem_contorno else None,
        "caixa_alta": caixa_alta,
        "sem_caixa": sem_caixa,
        "medidas": med,
        "angulo": angulo_bloco(T, texto),
        "solidez": _solidez(info.get("util"), texto.get("balao")),
    }


# ---------------------------------------------------------------- papéis e pesos
#
# Convenção de letreiro (Blambot, guias de typesetting de scanlation): UMA família
# p/ quase tudo; fala normal = regular; pensamento/narração = itálico; grito e
# ênfase = negrito-itálico (quase nunca negrito puro). No máximo +1 fonte de clima
# (terror/pincel/letra de mão) por capítulo, sistema se houver janela, e efeito
# sonoro à parte. A fonte de cada papel fica travada na série (guia de fontes).

PAPEL_CATEGORIA = {"fala": "fala", "sfx": "impacto", "pincel": "pincel", "terror": "terror",
                   "manuscrito": "manuscrito", "sistema": "sistema"}
CLIMA = ("terror", "pincel", "manuscrito")
INCL_FALSA = 0.2
# limiares (diferença p/ a fala normal da série); entrar > sair = histerese
ITALICO_ENTRA, ITALICO_SAI, ITALICO_ABSOLUTO = 0.15, 0.08, 0.33
GRITO_ENTRA, GRITO_SAI, GRITO_ESPINHO = 0.06, 0.03, 0.012
SOLIDEZ_ESPINHO = 0.95
BASE_PADRAO = {"incl": 0.08, "esp": 0.15}
PESO_PADRAO = 4          # quantas "medidas fictícias" a base padrão vale (capítulo curto)
MAX_HISTORICO = 300


def _papel(e: dict, texto: dict) -> str:
    cat = e["categoria"]
    if cat == "impacto":
        return "fala" if texto.get("balao") is not None else "sfx"
    return cat if cat in PAPEL_CATEGORIA else "fala"


def _base(valores: list[float], padrao: float) -> float:
    """Mediana (maioria) puxada p/ o padrão quando há poucas medidas."""
    if not valores:
        return padrao
    n = len(valores)
    return (n * float(np.median(valores)) + PESO_PADRAO * padrao) / (n + PESO_PADRAO)


def _pesos(estilos: list[dict], estado: dict) -> None:
    """Regular / itálico / negrito-itálico p/ cada fala, estável: compara com a fala
    normal da série (mediana) e usa histerese na ordem de leitura."""
    hist = estado.setdefault("base", {"incl": [], "esp": []})
    fala = [e for e in estilos if e["papel"] == "fala"]
    b_incl = _base(hist["incl"] + [e["medidas"]["incl"] for e in fala], BASE_PADRAO["incl"])
    b_esp = _base(hist["esp"] + [e["medidas"]["esp_rel"] for e in fala], BASE_PADRAO["esp"])
    # japonês/chinês/coreano: inclinação dos ideogramas não indica itálico e a
    # espessura só vale comparada com os próprios ideogramas da página
    cjk = [e["medidas"]["esp_rel"] for e in fala if e.get("sem_caixa")]
    b_esp_cjk = float(np.median(cjk)) if len(cjk) >= 3 else None
    ital_ant = grito_ant = False
    for e in estilos:
        if e["papel"] != "fala":
            e["peso"] = "regular"
            continue
        m = e["medidas"]
        if e.get("sem_caixa"):
            espinhoso = e.get("solidez", 1.0) < SOLIDEZ_ESPINHO
            grito = (e["categoria"] == "impacto" or (b_esp_cjk is not None and espinhoso
                                                     and m["esp_rel"] - b_esp_cjk >= GRITO_ENTRA))
            e["peso"] = "negrito-italico" if grito else "regular"
            grito_ant, ital_ant = grito, False
            continue
        d_esp, d_incl = m["esp_rel"] - b_esp, m["incl"] - b_incl
        espinhoso = e.get("solidez", 1.0) < SOLIDEZ_ESPINHO
        grito = (e["categoria"] == "impacto"
                 or d_esp >= (GRITO_SAI if grito_ant else GRITO_ENTRA)
                 or (espinhoso and d_esp >= GRITO_ESPINHO))
        ital = not grito and (d_incl >= (ITALICO_SAI if ital_ant else ITALICO_ENTRA)
                              or m["incl"] >= ITALICO_ABSOLUTO)
        e["peso"] = "negrito-italico" if grito else "italico" if ital else "regular"
        grito_ant, ital_ant = grito, ital
    hist["incl"] = (hist["incl"] + [e["medidas"]["incl"] for e in fala])[-MAX_HISTORICO:]
    hist["esp"] = (hist["esp"] + [e["medidas"]["esp_rel"] for e in fala])[-MAX_HISTORICO:]


def analisar_todos(arr: np.ndarray, textos: list[dict], infos: list[dict], idioma: str = "pt-BR",
                   traducoes: list[str] | None = None, estado: dict | None = None) -> list[dict]:
    """Estilo de cada texto + fonte por PAPEL (fala, clima, sistema, efeito).

    estado: memória da série (só RAM; o chamador guarda): fontes travadas por
    papel, histórico das medidas da fala e o clima usado em cada capítulo
    (chave "capitulo"). Sem estado, vale só p/ esta imagem.
    """
    estado = {} if estado is None else estado
    estilos = [analisar(arr, t, i, idioma) for t, i in zip(textos, infos)]
    for t, e in zip(textos, estilos):
        e["papel"] = _papel(e, t)

    # no máximo 1 clima por capítulo: o primeiro (ou o mais frequente) fica; o resto vira fala
    cap = estado.get("capitulo", "")
    clima_cap = estado.setdefault("clima_cap", {})
    climas = [e["papel"] for e in estilos if e["papel"] in CLIMA]
    if climas and cap not in clima_cap:
        clima_cap[cap] = max(set(climas), key=lambda p: (climas.count(p), -climas.index(p)))
        while len(clima_cap) > 30:
            del clima_cap[next(iter(clima_cap))]
    for e in estilos:
        if e["papel"] in CLIMA and e["papel"] != clima_cap.get(cap):
            e["papel"] = "fala"

    _pesos(estilos, estado)

    travadas = estado.setdefault("fontes", {})
    reg = fontes.registro()
    por_papel: dict[str, list[int]] = {}
    for k, e in enumerate(estilos):
        por_papel.setdefault(e["papel"], []).append(k)
    for papel, idx in por_papel.items():
        es = [estilos[k] for k in idx]
        alta = sum(e["caixa_alta"] for e in es) * 2 >= len(es)
        texto = " ".join(traducoes[k] for k in idx).replace("*", "") if traducoes else ""
        texto = texto.upper() if alta else texto
        base = travadas.get(papel)
        if base not in reg or (texto and not fontes.cobre(base, texto)):
            med = {c: float(np.median([e["medidas"][c] for e in es])) for c in es[0]["medidas"]}
            nova, _ = fontes.escolher(PAPEL_CATEGORIA[papel], med, alta, idioma, texto=texto,
                                      negrito=False, italico=False)
            if base not in reg:  # 1ª decisão do papel na série: trava
                travadas[papel] = nova
            base = nova          # (se a travada não tem alguma letra, só esta vez usa outra)
        for e in es:
            if papel in ("fala", "manuscrito", "sistema"):
                nome, it_falso = fontes.variante_peso(base, e["peso"])
                e["fonte"], e["k"] = nome, (INCL_FALSA if it_falso else 0.0)
            else:  # clima/efeito: a fonte já é o visual; imita a inclinação medida
                e["fonte"], e["k"] = base, None
            e["variante"] = e["peso"]
    return estilos
