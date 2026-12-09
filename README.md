# Tradutor de Mangá e Manhwa

**Traduz os balões de mangá, manhwa e quadrinhos direto na página que você
está lendo, no celular ou no computador.** O texto original some e a tradução
aparece no mesmo balão, com um estilo de letra de scan.

![Página original em inglês ao lado da mesma página traduzida para o português](docs/imagens/capa.jpg)

> **Projeto pessoal, ainda em evolução.** Na maior parte dos balões o resultado
> sai limpo, mas ainda há erros: às vezes a letra fica menor que a original, um
> texto muito estilizado é lido errado ou sobra uma marquinha no fundo. Veja
> [Limitações](#limitações-conhecidas).

---

## Como funciona

Você lê o capítulo normalmente, no site de sempre. Quando quiser a tradução,
arrasta uma chave no canto da tela. Daquele ponto para baixo, cada página é
enviada para um servidor que roda no seu próprio Mac, que faz quatro coisas:

![Os quatro passos: original, detecção dos balões e do texto, texto apagado e tradução escrita](docs/imagens/passo-a-passo.jpg)

1. **Acha os balões e o texto** com um modelo de IA treinado em quadrinhos. Na
   imagem, o verde marca os balões e o laranja, onde está o texto.
2. **Lê o texto e traduz.** Só o texto vai para a IA de tradução, nunca a imagem.
3. **Apaga só as letras**, reconstruindo o fundo atrás delas.
4. **Escreve a tradução** dentro do balão, com fonte de quadrinho, cor e
   inclinação parecidas com as do original, no tamanho que couber.

## Funciona em vários tipos de balão

Balões pretos com letra branca e caixa de narração com fundo colorido:

![Balões pretos e caixa de narração antes e depois](docs/imagens/caso-1.jpg)

Grito em balão espinhoso:

![Balão de grito antes e depois](docs/imagens/caso-2.jpg)

![Grito em balão espinhoso antes e depois](docs/imagens/caso-3.jpg)

Vários balões e legendas no mesmo quadro:

![Vários balões e legendas antes e depois](docs/imagens/caso-4.jpg)

## Lê vários idiomas

O idioma original é detectado sozinho: inglês, japonês (inclusive **vertical**,
como nos mangás), chinês, coreano, francês, alemão, italiano, espanhol, russo e
outros. A tradução sai no idioma que você escolher no menu (português, inglês,
espanhol, francês...).

![Japonês e coreano traduzidos para o português](docs/imagens/idiomas-1.jpg)

![Chinês e francês traduzidos para o português](docs/imagens/idiomas-2.jpg)

## Como fica na tela

![A chave desligada no canto, a chave ligada traduzindo, e o menu da extensão](docs/imagens/extensao.jpg)

- Tudo começa **desligado**. Em página com quadrinho aparece uma chave discreta
  no canto inferior esquerdo.
- Para ligar, **arraste** a bolinha para a direita. Um toque solto não liga,
  para você não gastar tradução sem querer.
- A tradução começa **na página em que você está** e segue para baixo. Logo
  depois aparece a opção de traduzir também o que já passou.
- Ligada, a chave fica verde e bem apagada. A **borda verde** em volta dela
  cresce conforme as páginas ficam prontas, e um ✓ aparece no fim do capítulo.
- Um toque na chave ligada **alterna entre original e traduzida**. Arrastar de
  volta desliga.
- O **×** só esconde a chave naquela página. Para excluir um site, use o menu
  da extensão, que pede confirmação.
- **Segurar o dedo numa imagem qualquer** mostra "Traduzir imagem", que
  traduz só aquela imagem.
- O próximo capítulo do mesmo site já abre traduzindo, enquanto o navegador
  estiver aberto.

## Privacidade

- O servidor **não grava nada em disco**: imagens e traduções ficam só na
  memória (por no máximo 1 hora) e somem ao reiniciar.
- **O endereço dos sites nunca sai do aparelho.** A extensão manda só um código
  embaralhado (hash) do capítulo e da série. Não há registro de acessos.
- A extensão **não grava os sites que você visita**. A única lista em disco é a
  de sites excluídos, que você mesmo monta.
- A IA de tradução (DeepSeek) recebe **apenas o texto** dos balões, nunca a
  imagem nem o site.
- O celular conversa com o Mac pela sua rede privada (Tailscale), protegida por
  senha.

## Limitações conhecidas

- A tradução às vezes fica **menor que a letra original**, quando o português é
  bem mais longo que o original.
- Letra **muito estilizada** ou onomatopeia desenhada pode ser lida errado.
- Em fundo muito detalhado pode sobrar uma **marca leve** onde estava o texto.
- Em scan que já está em inglês, a **onomatopeia coreana ou japonesa** desenhada
  no meio da arte não é traduzida; ela é tratada como parte do desenho.
- Texto vertical só em **japonês**.
- O servidor precisa de um **Mac com Apple Silicon**, porque a leitura do texto
  usa o Apple Vision.

---

# Parte técnica

## Arquitetura

```
Celular ou PC (extensão)  ──Tailscale──►  Mac (servidor FastAPI, porta 8765)
                                            1. detecta balões e texto (RT-DETR-v2)
                                            2. lê o texto: Apple Vision (detecção automática
                                               de idioma) ou manga-ocr (japonês vertical)
                                            3. traduz a página inteira num pedido (DeepSeek),
                                               com contexto do capítulo e glossário da série
                                            4. apaga: OpenCV (fundo liso) ou LaMa Manga (textura),
                                               com dupla checagem de "fantasma" e ajuste de tom
                                            5. escolhe a fonte (travada por série) e escreve
          ◄──────── imagem traduzida ───────┘
```

| Pasta / arquivo | O que é |
|---|---|
| `servidor/` | Servidor Python (uv). `pipeline.py` junta tudo; `servidor_http.py` é a API |
| `servidor/deteccao.py`, `ocr.py`, `vertical.py` | Detecção, OCR do Apple Vision, OCR de japonês vertical |
| `servidor/traducao.py` | Pedido à DeepSeek (prompt, glossário, ênfase) |
| `servidor/limpeza.py`, `lama_manga.py` | Remoção do texto |
| `servidor/estilo.py`, `fontes.py`, `desenho.py` | Estilo, escolha de fonte e desenho da tradução |
| `extensao/` | Extensão do Firefox (Manifest V2) |
| `extensao-chrome/` | Manifesto do Chrome (Manifest V3); usa os mesmos arquivos da `extensao/` |
| `docs/imagens/` | Imagens deste README (geradas por `servidor/demo_readme.py`) |

## Requisitos

- Mac com Apple Silicon, [uv](https://docs.astral.sh/uv/)
- Chave de API da [DeepSeek](https://platform.deepseek.com/)
- [Tailscale](https://tailscale.com/) no Mac e no celular
- Firefox para Android, ou Chrome/Edge/Brave no computador

## Instalação do servidor

```bash
cd servidor
uv sync
fontes/baixar_fontes.sh            # fontes livres (Google Fonts)

# modelos (uma vez só; depois o servidor liga sem internet)
uv run python -c "from huggingface_hub import snapshot_download as b; \
  b('ogkalu/comic-text-and-bubble-detector'); b('kha-white/manga-ocr-base'); \
  b('mayocream/lama-manga', local_dir='../modelos/lama-manga')"

cd ..
echo "DEEPSEEK_API_KEY=sua-chave" > .env
./iniciar.sh                       # porta 8765; gera TRADUTOR_TOKEN no .env na 1ª vez
```

- `iniciar.sh` liga o servidor offline (`HF_HUB_OFFLINE=1`) e com
  `caffeinate -i`, para o Mac não dormir.
- Para subir sozinho com o Mac, crie um LaunchAgent apontando para
  `iniciar.sh`. O projeto precisa ficar fora de `~/Downloads`, que o macOS
  bloqueia para serviços.
- Para voltar ao LaMa genérico, use `MANGA_LAMA=big` (precisa de
  `modelos/big-lama.pt`).

## Extensão no Firefox (Android ou computador)

```bash
npx web-ext lint -s extensao
# assinatura grátis, não listada (chaves em addons.mozilla.org → Ferramentas → API):
WEB_EXT_API_KEY=... WEB_EXT_API_SECRET=... npx web-ext sign --channel=unlisted -s extensao
```

No Firefox Android: Configurações → Sobre o Firefox → tocar 5× no logo → volte
em Configurações → **Instalar extensão a partir de arquivo**.

No menu da extensão, preencha o endereço do servidor (IP do Mac no Tailscale,
porta 8765) e a senha (`TRADUTOR_TOKEN` do `.env`), depois toque em **Testar
conexão**.

## Extensão no Chrome, Edge ou Brave (computador)

O Chrome do Android não aceita extensões; no computador não precisa assinar.

```bash
extensao-chrome/montar.sh          # gera dist/chrome/
```

Abra `chrome://extensions`, ligue o **Modo do desenvolvedor**, clique em
**Carregar sem compactação** e escolha a pasta `dist/chrome`.

## Fontes

O arquivo `servidor/fontes/catalogo.json` define as categorias: fala,
manuscrito, terror, impacto, sistema, pincel e reserva.

- Para usar fontes próprias (as de scan, por exemplo), crie uma pasta
  `servidor/fontes/<Família>/` com os `.ttf`/`.otf` e ponha o nome da família no
  catálogo. Regular, negrito, itálico e negrito-itálico são detectados sozinhos.
- A escolha fica travada por série: uma família para a fala (itálico para
  pensamento e narração, negrito-itálico para grito e ênfase) e no máximo uma
  fonte de "clima" por capítulo.
- Letras acentuadas que a fonte não tem (ç, ã, ê...) são montadas com a letra
  da própria fonte mais o acento.
- Sem as fontes de scan instaladas, o servidor usa as fontes livres de reserva.
- Fontes não vão para o git. Muitas fontes de scan são grátis só para uso não
  comercial.

## Testes

```bash
cd servidor
uv run python etapa2c3.py --serie          # pipeline completo nas amostras locais (amostras/)
uv run python etapa_idiomas.py             # páginas em vários idiomas (amostras-livres/)
uv run python demo_readme.py               # refaz as imagens deste README
```

As páginas de teste ficam fora do git. As de `amostras-livres/` são de
Pepper&Carrot e se baixam em `https://www.peppercarrot.com/0_sources/`.

## Créditos e licenças de terceiros

- **Imagens de exemplo:** [Pepper&Carrot](https://www.peppercarrot.com) de
  David Revoy, licença [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  As imagens deste README são versões traduzidas automaticamente (modificadas)
  das páginas originais.
- **Detector:** [ogkalu/comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) (Apache-2.0).
- **Japonês vertical:** [manga-ocr](https://github.com/kha-white/manga-ocr) /
  [kha-white/manga-ocr-base](https://huggingface.co/kha-white/manga-ocr-base) (Apache-2.0).
- **Remoção de texto:** modelo [mayocream/lama-manga](https://huggingface.co/mayocream/lama-manga)
  (MIT), derivado do Big-LaMa (Suvorov et al., Apache-2.0). Arquitetura FFC,
  ajuste de tom, composição só nas letras e supressão de ringing adaptados de
  [MangaTranslator](https://github.com/meangrinch/MangaTranslator) (Apache-2.0).
- **Prompt e glossário:** regras inspiradas em [MangaTranslator](https://github.com/meangrinch/MangaTranslator)
  (Apache-2.0) e [DeepManga](https://github.com/a2ngell/DeepManga) (MIT).
- **Hifenização:** [Pyphen](https://github.com/Kozea/Pyphen) (dicionários LibreOffice, GPL/LGPL/MPL).
- **Fontes livres:** Google Fonts (SIL OFL / Apache-2.0), baixadas pelo script.
- **Ideia e arquitetura de referência:** [FrankYomik](https://github.com/akitaonrails/FrankYomik)
  de Fabio Akita (AGPL-3.0). Este repositório começou como fork dele; o código
  foi reescrito.
