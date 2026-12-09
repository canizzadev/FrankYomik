"""Etapa 2d: servidor HTTP que a extensão chama.

POST /traduzir?idioma=pt-BR&capitulo=<id>&serie=<id>   corpo = bytes da imagem
    → image/webp traduzida (cabeçalhos X-Tempo, X-Cache, X-Textos)
GET  /saude                                  → estado, versão, fila

- Modelos ficam carregados (aquecidos na partida).
- Uma tira por vez (GPU/Vision não gostam de concorrência); pedidos esperam na fila.
- PRIVACIDADE: nada é gravado em disco. Cache só na memória (poucas tiras, some em
  1 h ou ao reiniciar). O capítulo chega como um código (hash) gerado no celular:
  o servidor nunca vê o endereço do site. Sem registro de acessos.
- Contexto por capítulo: balões anteriores do mesmo capítulo vão p/ o tradutor
  (só na memória, apagado em 1 h).
- Estilo por série (fonte travada por papel, medidas da fala normal): só na
  memória, mesmo limite/validade do glossário.
- Glossário por série (nomes e termos recorrentes, origem → tradução): também
  só na memória, poucas séries, poucos termos, some em 1 h sem uso. A série
  chega como outro código (hash do endereço sem o número do capítulo); sem ele,
  vale o do capítulo.
- Autenticação: cabeçalho X-Token = TRADUTOR_TOKEN do .env.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import secrets
import time
from collections import OrderedDict
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image

RAIZ = Path(__file__).resolve().parent.parent
ENV = RAIZ / ".env"
load_dotenv(ENV)

# gera token na primeira vez (fica no .env, nunca no código)
if not os.environ.get("TRADUTOR_TOKEN"):
    tok = secrets.token_urlsafe(24)
    with open(ENV, "a") as f:
        f.write(f"\n# senha que a extensão usa p/ falar com o servidor\nTRADUTOR_TOKEN={tok}\n")
    os.environ["TRADUTOR_TOKEN"] = tok
TOKEN = os.environ["TRADUTOR_TOKEN"]

VERSAO = "0.3.2"  # mude quando o pipeline mudar → invalida o cache
CACHE_MAX = 12          # tiras guardadas na memória (para rolar p/ cima/baixo sem retraduzir)
VALIDADE_S = 3600       # cache e contexto somem depois de 1 h sem uso
MAX_SERIES = 20         # glossários guardados (um por série)
MAX_TERMOS = 200        # termos por série (sai o usado há mais tempo)
MAX_BYTES = 40 * 1024 * 1024
MAX_PIXELS = 40_000_000

app = FastAPI(title="Tradutor de manhwa", version=VERSAO)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"],
                   allow_headers=["*"], expose_headers=["X-Tempo", "X-Cache", "X-Textos"])

_trava = asyncio.Lock()
_fila = 0
_contextos: OrderedDict[str, tuple[float, list[tuple[str, str]]]] = OrderedDict()
_cache: OrderedDict[str, tuple[float, bytes, int]] = OrderedDict()
_glossarios: OrderedDict[str, tuple[float, OrderedDict[str, str]]] = OrderedDict()
# estilo da série: fontes travadas por papel, medidas da fala, clima por capítulo (só RAM)
_estilos: OrderedDict[str, tuple[float, dict]] = OrderedDict()


def _estilo_serie(chave: str) -> dict:
    if not chave:
        return {}
    est = _estilos[chave][1] if chave in _estilos else {}
    _estilos[chave] = (time.time(), est)
    _estilos.move_to_end(chave)
    while len(_estilos) > MAX_SERIES:
        _estilos.popitem(last=False)
    return est


def _codigo(v: str) -> str:
    """Só aceita código opaco (hex até 64); nunca um endereço de site."""
    v = (v or "").lower()
    return v if len(v) <= 64 and all(c in "0123456789abcdef" for c in v) else ""


def _guardar_termos(chave: str, novos: dict[str, str], usados: list[str]) -> None:
    """Junta termos novos ao glossário da série (LRU de termos e de séries)."""
    if not chave:
        return
    _, gl = _glossarios.get(chave, (0.0, OrderedDict()))
    for o in usados:  # usados nesta página: ficam "frescos"
        if o in gl:
            gl.move_to_end(o)
    for o, t in novos.items():
        gl[o] = t
        gl.move_to_end(o)
    while len(gl) > MAX_TERMOS:
        gl.popitem(last=False)
    _glossarios[chave] = (time.time(), gl)
    _glossarios.move_to_end(chave)
    while len(_glossarios) > MAX_SERIES:
        _glossarios.popitem(last=False)


def _limpar_velhos():
    agora = time.time()
    for d in (_cache, _contextos, _glossarios, _estilos):
        for k in [k for k, v in d.items() if agora - v[0] > VALIDADE_S]:
            del d[k]
_pipeline = None


def _carregar():
    global _pipeline
    import pipeline  # importa torch, modelos etc.
    _pipeline = pipeline
    # aquece: detector, LaMa e Apple Vision na primeira tira custam ~20 s
    from deteccao import _carregar as det
    from limpeza import _carregar_lama
    from ocr import ler
    import fontes
    det()
    _carregar_lama()
    ler(Image.new("RGB", (200, 60), "white"))
    fontes.perfis()


@app.on_event("startup")
async def _inicio():
    await asyncio.to_thread(_carregar)


def _checar(req: Request):
    if not secrets.compare_digest(req.headers.get("x-token", ""), TOKEN):
        raise HTTPException(401, "token inválido")


@app.get("/saude")
async def saude(req: Request):
    r = {"ok": _pipeline is not None, "versao": VERSAO, "fila": _fila}
    if "x-token" in req.headers:  # o teste de conexão também confere a senha
        r["token_ok"] = secrets.compare_digest(req.headers.get("x-token", ""), TOKEN)
    return r


@app.post("/traduzir")
async def traduzir(req: Request, idioma: str = "pt-BR", capitulo: str = "", serie: str = ""):
    global _fila
    _checar(req)
    capitulo = _codigo(capitulo)
    serie = _codigo(serie) or capitulo  # sem série: glossário vale só p/ o capítulo
    chave_gl = f"{serie}|{idioma[:16]}" if serie else ""  # glossário é por idioma também
    dados = await req.body()
    if not dados or len(dados) > MAX_BYTES:
        raise HTTPException(413, "imagem vazia ou grande demais")

    _limpar_velhos()
    chave = hashlib.sha256(dados + f"|{idioma}|{VERSAO}".encode()).hexdigest()
    if chave in _cache:
        _, corpo, n = _cache[chave]
        _cache[chave] = (time.time(), corpo, n)
        _cache.move_to_end(chave)
        return Response(corpo, media_type="image/webp",
                        headers={"X-Cache": "hit", "X-Tempo": "0", "X-Textos": str(n)})

    try:
        img = Image.open(io.BytesIO(dados))
        if img.width * img.height > MAX_PIXELS:
            raise HTTPException(413, "imagem com pixels demais")
        img = img.convert("RGB")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "não é uma imagem válida")

    # imagem pequena (ícone, banner) → devolve igual
    if img.width < 300 or img.height < 300:
        return Response(dados, media_type=req.headers.get("content-type", "image/webp"),
                        headers={"X-Cache": "skip", "X-Tempo": "0", "X-Textos": "0"})

    _fila += 1
    try:
        async with _trava:
            t0 = time.time()
            ctx = _contextos[capitulo][1] if capitulo in _contextos else []
            gl = dict(_glossarios[chave_gl][1]) if chave_gl in _glossarios else {}
            est = _estilo_serie(chave_gl)
            est["capitulo"] = capitulo
            saida, meta = await asyncio.to_thread(_pipeline.processar, img, idioma, ctx, gl, est)
            dt = time.time() - t0
    finally:
        _fila -= 1

    if capitulo:
        _contextos[capitulo] = (time.time(), (ctx + [(t["texto"], t["traducao"]) for t in meta["textos"]])[-60:])
        _contextos.move_to_end(capitulo)
        while len(_contextos) > 10:
            _contextos.popitem(last=False)
    if chave_gl:
        lidos = " ".join(t["texto"] for t in meta["textos"]).lower()
        _guardar_termos(chave_gl, meta.get("termos_novos") or {},
                        [o for o in gl if o.lower() in lidos])

    buf = io.BytesIO()
    saida.save(buf, format="WEBP", quality=88, method=4)
    corpo = buf.getvalue()
    _cache[chave] = (time.time(), corpo, len(meta["textos"]))
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)
    return Response(corpo, media_type="image/webp",
                    headers={"X-Cache": "miss", "X-Tempo": f"{dt:.2f}", "X-Textos": str(len(meta["textos"]))})
