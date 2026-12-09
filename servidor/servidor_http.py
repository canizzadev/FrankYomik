"""Etapa 2d: servidor HTTP que a extensão chama.

POST /traduzir?idioma=pt-BR&capitulo=<id>   corpo = bytes da imagem
    → image/webp traduzida (cabeçalhos X-Tempo, X-Cache, X-Textos)
GET  /saude                                  → estado, versão, fila

- Modelos ficam carregados (aquecidos na partida).
- Uma tira por vez (GPU/Vision não gostam de concorrência); pedidos esperam na fila.
- PRIVACIDADE: nada é gravado em disco. Cache só na memória (poucas tiras, some em
  1 h ou ao reiniciar). O capítulo chega como um código (hash) gerado no celular:
  o servidor nunca vê o endereço do site. Sem registro de acessos.
- Contexto por capítulo: balões anteriores do mesmo capítulo vão p/ o tradutor
  (só na memória, apagado em 1 h).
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

VERSAO = "0.2.1"  # mude quando o pipeline mudar → invalida o cache
CACHE_MAX = 12          # tiras guardadas na memória (para rolar p/ cima/baixo sem retraduzir)
VALIDADE_S = 3600       # cache e contexto somem depois de 1 h sem uso
MAX_BYTES = 40 * 1024 * 1024
MAX_PIXELS = 40_000_000

app = FastAPI(title="Tradutor de manhwa", version=VERSAO)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"],
                   allow_headers=["*"], expose_headers=["X-Tempo", "X-Cache", "X-Textos"])

_trava = asyncio.Lock()
_fila = 0
_contextos: OrderedDict[str, tuple[float, list[tuple[str, str]]]] = OrderedDict()
_cache: OrderedDict[str, tuple[float, bytes, int]] = OrderedDict()


def _limpar_velhos():
    agora = time.time()
    for d in (_cache, _contextos):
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
async def traduzir(req: Request, idioma: str = "pt-BR", capitulo: str = ""):
    global _fila
    _checar(req)
    if not all(c in "0123456789abcdef" for c in capitulo) or len(capitulo) > 64:
        capitulo = ""  # só aceita código opaco; nunca um endereço de site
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
            saida, meta = await asyncio.to_thread(_pipeline.processar, img, idioma, ctx)
            dt = time.time() - t0
    finally:
        _fila -= 1

    if capitulo:
        _contextos[capitulo] = (time.time(), (ctx + [(t["texto"], t["traducao"]) for t in meta["textos"]])[-60:])
        _contextos.move_to_end(capitulo)
        while len(_contextos) > 10:
            _contextos.popitem(last=False)

    buf = io.BytesIO()
    saida.save(buf, format="WEBP", quality=88, method=4)
    corpo = buf.getvalue()
    _cache[chave] = (time.time(), corpo, len(meta["textos"]))
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)
    return Response(corpo, media_type="image/webp",
                    headers={"X-Cache": "miss", "X-Tempo": f"{dt:.2f}", "X-Textos": str(len(meta["textos"]))})
