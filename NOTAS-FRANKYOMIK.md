# Notas — FrankYomik (Fase 1)

Repo clonado em `referencia/FrankYomik` (só leitura, não executar).

## Licenças
- Código FrankYomik: **AGPL-3.0**. Uso pessoal: livre. Se um dia distribuir nosso projeto com código copiado dele → nosso projeto vira AGPL também.
- Detector `ogkalu/comic-text-and-bubble-detector`: **Apache-2.0** (livre). ~170 MB (safetensors) ou ONNX int8 43 MB.
- Fonte Comic Neue: OFL (livre). Tem acentos latinos → serve p/ PT.

## Como ele funciona (manga_translate)
1. RT-DETR-v2 detecta: balão, texto, SFX (`server/kindle/bubble_detector.py`).
2. Máscara do balão: limiar de branco (>200) + componente conectado que contém o centro do balão (`extract_bubble_mask_manga`). Fallback = retângulo.
3. OCR: manga-ocr (só japonês). Webtoon: EasyOCR coreano.
4. Tradução: Qwen3 14B local (Ollama), página inteira de uma vez (`docs/page_batched_translation.md`).
5. Limpeza: preenche balão com branco dentro da máscara (determinístico, sem IA). LaMa só em webtoon (arte colorida).
6. Render: `server/kindle/text_renderer.py` — quebra de linha, busca do maior tamanho de fonte que cabe, área segura dentro da máscara.

Infra dele: Go API + Redis + worker Python + cache. Pesado demais p/ nosso uso.

## Extensão dele
- Chromium MV3, só Kindle JP e Naver Webtoon. Service worker (Firefox prefere `background.scripts`).
- Não serve direto → escrevemos a nossa, genérica, p/ Firefox.

## Decisões p/ nosso projeto
| Parte | Nossa escolha | Por quê |
|---|---|---|
| Servidor | 1 processo Python (FastAPI), sem Go/Redis | simples, uso pessoal |
| Detector | mesmo modelo RT-DETR-v2 (Apache) rodando no M4 (MPS/ONNX) | precisão alta comprovada |
| OCR | Apple Vision (nativo macOS) p/ EN/ZH/KO/JA horizontal; manga-ocr p/ japonês vertical (depois) | rápido, multilíngue, grátis |
| Tradução | DeepSeek API, página inteira em JSON, idioma destino configurável | barato, contexto entre balões |
| Limpeza | ideia da máscara branca dele (reescrita) | funciona p/ balão branco |
| Render | lógica de ajuste de fonte inspirada no `text_renderer.py`; Comic Neue (latim) + Noto Sans CJK (chinês/japonês/coreano) | caber no balão |
| Extensão | nossa, Firefox, genérica | sites quaisquer |

## Fora do escopo inicial
- Texto fora de balão (narração sobre arte, SFX) → fase 5.
- Webtoon colorido com LaMa → fase 5.
