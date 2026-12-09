"""Tradução dos balões via DeepSeek (API compatível com OpenAI).

Uma tira inteira = um pedido. Os balões vão numerados na ordem de leitura,
para o modelo entender a conversa. Traduções anteriores do mesmo capítulo
podem ir como contexto (nomes e tom consistentes).
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

URL = "https://api.deepseek.com/chat/completions"
MODELO = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

NOMES_IDIOMA = {
    "pt-BR": "português do Brasil",
    "en": "English",
    "es": "español",
    "zh-Hans": "简体中文",
    "ja": "日本語",
    "ko": "한국어",
}

SISTEMA = """Você é tradutor profissional de manhwa/mangá (scanlation).
Traduza cada balão para {idioma}.
Regras:
- Linguagem natural e coloquial, como um leitor nativo falaria. Mantenha o tom (raiva, ironia, medo, formalidade de nobres).
- Mantenha nomes próprios, títulos e termos de cultivo/artes marciais consistentes com o contexto anterior.
- Mantenha reticências, "!!", "?!" e interrupções do original.
- Seja conciso: o texto precisa caber no mesmo balão. Evite ficar muito mais longo que o original.
- Escreva em caixa normal (maiúsculas e minúsculas); a formatação visual é feita depois.
- Frases cortadas entre balões seguidos devem continuar fluindo entre eles.
- Gênero: você NÃO vê a imagem, então não sabe quem fala. Só use masculino/feminino quando o contexto deixar claro (nome, "ele/ela", título). Na dúvida, prefira frases neutras que não marquem gênero de quem fala (ex.: "I'm not that weak" → "Não sou tão frágil assim" ou "Eu aguento", e não "fraca/fraco"; "I'm tired" → "Estou sem forças", e não "cansada/cansado"). Nunca invente feminino.
- Responda SOMENTE JSON: {{"traducoes": [{{"id": <número>, "texto": "<tradução>"}}]}} com todos os ids."""


def _pedir(mensagens: list[dict]) -> dict:
    chave = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not chave:
        raise RuntimeError("DEEPSEEK_API_KEY vazia no .env")
    corpo = json.dumps({
        "model": MODELO,
        "messages": mensagens,
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(URL, data=corpo, headers={
        "Authorization": f"Bearer {chave}",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def traduzir(textos: list[str], idioma: str = "pt-BR",
             contexto: list[tuple[str, str]] | None = None) -> tuple[list[str], dict]:
    """Traduz lista de textos. Retorna (traduções na mesma ordem, uso de tokens)."""
    if not textos:
        return [], {}
    nome = NOMES_IDIOMA.get(idioma, idioma)
    partes = []
    if contexto:
        ant = "\n".join(f"- {o} => {t}" for o, t in contexto[-30:])
        partes.append(f"Contexto (balões anteriores já traduzidos):\n{ant}\n")
    partes.append("Balões desta página, em ordem de leitura:")
    partes.append(json.dumps([{"id": i, "texto": t} for i, t in enumerate(textos)], ensure_ascii=False))
    msgs = [
        {"role": "system", "content": SISTEMA.format(idioma=nome)},
        {"role": "user", "content": "\n".join(partes)},
    ]
    resp = _pedir(msgs)
    conteudo = resp["choices"][0]["message"]["content"]
    dados = json.loads(conteudo)
    por_id = {int(t["id"]): str(t["texto"]).strip() for t in dados.get("traducoes", [])}
    saida = [por_id.get(i, textos[i]) for i in range(len(textos))]  # falha → mantém original
    return saida, resp.get("usage", {})
