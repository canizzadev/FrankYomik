"""Tradução dos balões via DeepSeek (API compatível com OpenAI).

Uma tira inteira = um pedido. Os balões vão numerados na ordem de leitura,
para o modelo entender a conversa. Traduções anteriores do mesmo capítulo
podem ir como contexto (nomes e tom consistentes), junto com o glossário da
série (nomes/termos recorrentes). Só TEXTO sai do Mac, nunca imagem.

Saída de cada item:
- "" (vazio) = o OCR leu ruído do desenho, não texto → o pipeline não mexe ali;
- **palavra** / *palavra* = ênfase (negrito/itálico), desenhada pelo desenho.py.
"""
from __future__ import annotations

import json
import os
import re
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
    "fr": "français",
    "de": "Deutsch",
    "it": "italiano",
    "zh-Hant": "繁體中文",
}

MAX_GLOSSARIO_PEDIDO = 60   # termos do glossário mandados por pedido
MAX_TERMOS_NOVOS = 20       # termos novos aceitos por resposta
MAX_LEN_TERMO = 60

SISTEMA = """Você é tradutor profissional de manhwa/mangá (scanlation).
Traduza cada item para {idioma}. O original pode estar em qualquer idioma (inglês, japonês, chinês, coreano, francês, alemão, italiano, espanhol...).
Os textos vêm de OCR automático (pode haver letras trocadas, palavras faltando ou fora de ordem). Itens com "solto": true estão fora de balão (narração, placa, efeito sonoro ou possível falso positivo).

Regras:
- Linguagem natural e falada, como um leitor nativo diria; nada de tradução literal ("traduzês"). Traduza sentido, gírias e intenção. Mantenha o tom (raiva, ironia, medo, formalidade de nobres, jeito de criança).
- Erros de OCR: se uma fala real ficou embaralhada ou com letras trocadas, deduza pelo contexto o texto pretendido e traduza esse. Não invente sentido para lixo.
- Ruído: se o item claramente NÃO é texto (pedaço do desenho, textura, rabisco, letras aleatórias sem sentido nenhum), devolva "texto": "" (string vazia). Aí o original fica intacto. Na dúvida entre fala estranha e ruído, traduza.
- Efeitos sonoros e onomatopeias: adapte para onomatopeias naturais em {idioma} (ex.: em português "BAM", "CRAC", "TUM", "VUSH", "Hã?!", "Hmpf"). Nunca deixe a onomatopeia em inglês/romanizada (nada de "THUD", "SLAM", "GASP"). Risadas, gemidos e gaguejos também no jeito do idioma ("H-Hã?", "Hahaha").
- Nomes japoneses, chineses e coreanos: translitere (Hepburn sem macron, pinyin, romanização revisada), salvo grafia oficial já usada no glossário/contexto.
- Nomes próprios, títulos e termos recorrentes: sempre a mesma grafia, seguindo o glossário e o contexto anterior. Honoríficos (-nim, -sama, -ssi, -dono, -kun...): adapte com naturalidade pelo tom/forma de tratamento ("senhor", "mestre", "Vossa Alteza") ou omita; não use possessivo forçado ("meu senhor" só se o original disser). Sem notas do tradutor, sem parênteses explicativos.
- Mantenha reticências, "!!", "?!" e interrupções do original (escreva reticências como "...").
- Seja conciso: o texto precisa caber no mesmo balão. Evite ficar muito mais longo que o original.
- Escreva em caixa normal (maiúsculas e minúsculas); a formatação visual é feita depois.
- Ênfase: marque com **negrito** só a palavra que a fala realmente grita ou destaca, e com *itálico* uma palavra sussurrada/pensada com peso. Use pouco (no máximo 1-2 palavras por item) e nunca o item inteiro. Não use asteriscos para mais nada.
- Frases cortadas entre balões seguidos devem continuar fluindo entre eles (um item por id; nunca junte nem deixe vazio um item que é fala).
- Se o item já estiver em {idioma} ou for só pontuação, devolva igual.
- Gênero: você NÃO vê a imagem, então não sabe quem fala. Só use masculino/feminino quando o contexto deixar claro (nome, "ele/ela", título). Na dúvida, prefira frases neutras que não marquem gênero de quem fala (ex.: "I'm not that weak" → "Não sou tão frágil assim" ou "Eu aguento", e não "fraca/fraco"; "I'm tired" → "Estou sem forças", e não "cansada/cansado"). Nunca invente feminino.
- Glossário: em "termos", liste os nomes e termos recorrentes DESTA série que aparecem nesta página e ainda não estão no glossário (nomes de personagens, títulos e cargos, lugares, organizações, técnicas). Pule palavras comuns de dicionário. Formato: {{"origem": "<como está no original>", "traducao": "<como você traduziu>"}}. Lista vazia se não houver.
- Responda SOMENTE JSON: {{"traducoes": [{{"id": <número>, "texto": "<tradução>"}}], "termos": [...]}} com todos os ids."""

# marcadores que alguns modelos usam para "não é texto"
_MARCAS_RUIDO = {"[ruido]", "[ruído]", "[ocr failed]", "[noise]", "[vazio]", "<ruido>", "-"}
_ENFASE = re.compile(r"\*{1,3}")


def sem_marcas(t: str) -> str:
    """Tira os asteriscos de ênfase (p/ contexto, glossário, medidas)."""
    return _ENFASE.sub("", t or "")


def _limpar_enfase(t: str) -> str:
    """Ênfase no item inteiro não diz nada (a fonte já copia o original): tira."""
    puro = sem_marcas(t).strip()
    if not puro:
        return ""
    if t.count("*") % 2:  # asterisco solto/desparelhado: descarta todos
        return puro
    m = re.fullmatch(r"\s*(\*{1,3})(.+?)\1\s*([!?.…~]*)\s*", t, re.S)
    if m and "*" not in m.group(2):
        return puro
    return t.strip()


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


def _lista(dados, chaves: tuple[str, ...], campo: str) -> list[dict]:
    """Acha a lista na resposta mesmo se o modelo variar a chave ("traduções"...)."""
    if not isinstance(dados, dict):
        return []
    for k in chaves:
        if isinstance(dados.get(k), list):
            return [t for t in dados[k] if isinstance(t, dict)]
    for v in dados.values():  # qualquer lista de objetos com o campo esperado
        if isinstance(v, list) and v and all(isinstance(t, dict) and campo in t for t in v):
            return v
    return []


def _glossario_relevante(glossario: dict[str, str] | None, textos: list[str]) -> list[tuple[str, str]]:
    """Termos que aparecem nesta página primeiro; completa com os mais recentes."""
    if not glossario:
        return []
    tudo = " ".join(textos).lower()
    itens = list(glossario.items())
    presentes = [(o, t) for o, t in itens if o.lower() in tudo]
    resto = [(o, t) for o, t in reversed(itens) if o.lower() not in tudo]
    return (presentes + resto)[:MAX_GLOSSARIO_PEDIDO]


def _termos_validos(brutos) -> dict[str, str]:
    out: dict[str, str] = {}
    if not isinstance(brutos, list):
        return out
    for t in brutos[:MAX_TERMOS_NOVOS * 2]:
        if not isinstance(t, dict):
            continue
        o = sem_marcas(str(t.get("origem", ""))).strip()
        tr = sem_marcas(str(t.get("traducao", ""))).strip()
        if not o or not tr or len(o) > MAX_LEN_TERMO or len(tr) > MAX_LEN_TERMO:
            continue
        if not any(c.isalpha() for c in o):
            continue
        out[o] = tr
        if len(out) >= MAX_TERMOS_NOVOS:
            break
    return out


def traduzir_com_glossario(textos: list[str], idioma: str = "pt-BR",
                           contexto: list[tuple[str, str]] | None = None,
                           glossario: dict[str, str] | None = None,
                           soltos: list[bool] | None = None,
                           ) -> tuple[list[str], dict, dict[str, str]]:
    """Traduz lista de textos. Retorna (traduções na mesma ordem, uso de tokens,
    termos novos do glossário). Tradução "" = ruído (não é texto)."""
    if not textos:
        return [], {}, {}
    nome = NOMES_IDIOMA.get(idioma, idioma)
    partes = []
    gl = _glossario_relevante(glossario, textos)
    if gl:
        partes.append("Glossário da série (use exatamente estas traduções):\n"
                      + "\n".join(f"- {o} -> {t}" for o, t in gl) + "\n")
    if contexto:
        ant = "\n".join(f"- {o} => {sem_marcas(t)}" for o, t in contexto[-30:])
        partes.append(f"Contexto (balões anteriores já traduzidos):\n{ant}\n")
    partes.append("Itens desta página, em ordem de leitura:")
    itens = []
    for i, t in enumerate(textos):
        d = {"id": i, "texto": t}
        if soltos and i < len(soltos) and soltos[i]:
            d["solto"] = True
        itens.append(d)
    partes.append(json.dumps(itens, ensure_ascii=False))
    msgs = [
        {"role": "system", "content": SISTEMA.format(idioma=nome)},
        {"role": "user", "content": "\n".join(partes)},
    ]
    resp = _pedir(msgs)
    conteudo = resp["choices"][0]["message"]["content"]
    dados = json.loads(conteudo)
    por_id: dict[int, str] = {}
    for t in _lista(dados, ("traducoes", "traduções", "translations", "itens"), "id"):
        try:
            i = int(t["id"])
        except (KeyError, TypeError, ValueError):
            continue
        bruto = next((t[k] for k in ("texto", "traducao", "tradução", "text", "translation") if k in t), None)
        txt = "" if bruto is None else str(bruto).strip()
        if txt.lower() in _MARCAS_RUIDO:
            txt = ""
        por_id[i] = _limpar_enfase(txt)
    saida = [por_id.get(i, textos[i]) for i in range(len(textos))]  # falha → mantém original
    termos = _termos_validos(_lista(dados, ("termos", "terms", "glossario", "glossário"), "origem"))
    if glossario:
        termos = {o: t for o, t in termos.items() if o not in glossario}
    return saida, resp.get("usage", {}), termos


def traduzir(textos: list[str], idioma: str = "pt-BR",
             contexto: list[tuple[str, str]] | None = None) -> tuple[list[str], dict]:
    """Compatível com a versão antiga: (traduções, uso de tokens)."""
    saida, uso, _ = traduzir_com_glossario(textos, idioma, contexto)
    return saida, uso
