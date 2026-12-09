# Tradutor de manhwa/mangá (servidor pessoal + extensão Firefox)

Traduz os balões de manhwa e mangá direto na página, no celular, para o idioma
que você escolher. O texto original é apagado e a tradução é escrita no lugar,
dentro do balão, com cor, inclinação e estilo parecidos com o original.

```
Celular (Firefox + extensão)  ──Tailscale──►  Mac (servidor)
                                                1. detecta balões e texto (RT-DETR-v2)
                                                2. lê o texto (Apple Vision)
                                                3. traduz (DeepSeek, só o texto)
                                                4. apaga o original (OpenCV / LaMa) e confere
                                                   se sobrou sombra; se sobrou, apaga de novo
                                                5. escreve a tradução no balão
          ◄──────── imagem traduzida ───────────┘
```

Inspirado no [FrankYomik](https://github.com/akitaonrails/FrankYomik) de
Fabio Akita (este repositório começou como fork dele). O código aqui foi
reescrito: servidor Python único, extensão genérica para qualquer site e
tradução para qualquer idioma.

## Privacidade

- O servidor **não grava nada em disco**: imagens e traduções ficam só na
  memória (até 12 tiras, por no máximo 1 hora) e somem ao reiniciar.
- O endereço do site **nunca sai do celular**: o capítulo é identificado por um
  hash SHA-256 gerado na extensão. Sem registro de acessos.
- A extensão não grava os sites que você visita. A única lista em disco é a de
  "sites sem botão", montada por você e guardada só no celular. Os sites em que
  você ligou a tradução ficam só na memória do Firefox, para o próximo capítulo
  abrir traduzindo, e somem ao fechar o navegador.
- A DeepSeek recebe **apenas o texto** dos balões (nunca a imagem nem o site).

## Requisitos

- macOS com Apple Silicon (OCR usa o Apple Vision), [uv](https://docs.astral.sh/uv/)
- Chave de API da DeepSeek
- Tailscale no Mac e no celular
- Firefox para Android (aceita extensões)

## Instalação do servidor

```bash
cd servidor
uv sync
fontes/baixar_fontes.sh
mkdir -p ../modelos && curl -L -o ../modelos/big-lama.pt \
  https://github.com/enesmsahin/simple-lama-inpainting/releases/download/v0.1.0/big-lama.pt
cd ..
echo "DEEPSEEK_API_KEY=sua-chave" > .env
./iniciar.sh            # porta 8765; gera TRADUTOR_TOKEN no .env na 1ª vez
```

`iniciar.sh` usa `caffeinate -i` para o Mac não dormir com o servidor ligado.
Para subir sozinho com o Mac, crie um LaunchAgent apontando para `iniciar.sh`
(o projeto precisa ficar fora de `~/Downloads`, que o macOS bloqueia).

## Extensão

```bash
cd extensao
npx web-ext lint
# assinatura gratuita, não listada (chaves em addons.mozilla.org):
WEB_EXT_API_KEY=... WEB_EXT_API_SECRET=... npx web-ext sign --channel=unlisted
```

No Firefox Android: Configurações → Sobre → tocar 5× no logo →
Configurações → "Instalar extensão a partir de arquivo". No menu da extensão:
endereço do servidor (IP do Mac no Tailscale, porta 8765), senha
(`TRADUTOR_TOKEN`), idioma, botão liga/desliga e a lista de sites sem botão.

Uso:
- Tudo começa desligado. Em página com quadrinho aparece no canto inferior
  esquerdo uma chave liga/desliga no estilo do iPhone (cinza, meio
  transparente). Para ligar, **arraste** a bolinha para a direita: um toque
  solto não liga, para não gastar tradução sem querer. A tradução começa **na
  página atual e vai para baixo**. Logo depois aparece a opção de traduzir
  também o que já passou.
- Ligada, a chave fica verde e bem apagada. Uma borda verde em volta dela
  cresce conforme as páginas ficam prontas, e enquanto traduz a chave fica um
  pouco mais visível. Um toque alterna entre original e traduzida; arrastar de
  volta desliga.
- O × só esconde a chave naquela página. Para excluir um site, abra o menu da
  extensão e toque em "Excluir este site da tradução automática" (pede
  confirmação; dá para incluir de novo). Buscadores, vídeo e redes sociais já
  ficam de fora.
- Segurar o dedo em qualquer imagem mostra "Traduzir imagem", que traduz só
  aquela imagem. Segurar de novo enquanto o aviso está na tela abre o menu
  normal do Firefox.

## Fontes

`servidor/fontes/catalogo.json` define as categorias (fala, manuscrito, terror,
impacto, sistema, pincel e reserva). Para usar fontes próprias, crie uma pasta
`servidor/fontes/<Família>/` com os `.ttf`/`.otf` (regular, negrito, itálico e
negrito-itálico são detectados sozinhos) e ponha o nome da família no catálogo.
O cache de medidas (`perfis.json`) se refaz sozinho.

- A escolha fica travada por série, só na memória: uma família para a fala
  (itálico para pensamento e narração, negrito-itálico para grito e ênfase), no
  máximo uma fonte de clima por capítulo e uma para janelas de sistema.
- Letras acentuadas que a fonte não tem (ç, ã, ê...) são montadas com a letra
  da própria fonte mais o acento.
- Fontes e licenças de terceiros não vão para o git. Várias fontes de scan são
  grátis só para uso não comercial.

## Créditos e licenças de terceiros

- Detector: [ogkalu/comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) (Apache-2.0)
- Remoção de texto: modelo [mayocream/lama-manga](https://huggingface.co/mayocream/lama-manga) (MIT), derivado do Big-LaMa (Suvorov et al., Apache-2.0). Arquitetura FFC, ajuste de tom, composição só nas letras e supressão de ringing adaptados de [MangaTranslator](https://github.com/meangrinch/MangaTranslator) (Apache-2.0)
- Regras do prompt e glossário inspirados em [MangaTranslator](https://github.com/meangrinch/MangaTranslator) (Apache-2.0) e [DeepManga](https://github.com/a2ngell/DeepManga) (MIT)
- Hifenização: [Pyphen](https://github.com/Kozea/Pyphen) (dicionários LibreOffice, GPL/LGPL/MPL)
- Fontes livres: Google Fonts (SIL OFL / Apache-2.0), baixadas pelo script
- Ideia e arquitetura de referência: FrankYomik (AGPL-3.0)
