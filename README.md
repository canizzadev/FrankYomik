# Tradutor de manhwa/mangá (servidor pessoal + extensão Firefox)

Traduz os balões de manhwa e mangá direto na página, no celular, para o idioma
que você escolher. O texto original é apagado e a tradução é escrita no lugar,
dentro do balão, com cor, inclinação e estilo parecidos com o original.

```
Celular (Firefox + extensão)  ──Tailscale──►  Mac (servidor)
                                                1. detecta balões e texto (RT-DETR-v2)
                                                2. lê o texto (Apple Vision)
                                                3. traduz (DeepSeek, só o texto)
                                                4. apaga o original (OpenCV / LaMa)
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
- A extensão não guarda lista de sites; só um liga/desliga geral.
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
(`TRADUTOR_TOKEN`), idioma, liga/desliga.

## Fontes

`servidor/fontes/catalogo.json` define as categorias (fala, pincel, impacto,
sistema, terror). Para usar fontes próprias, coloque o `.ttf`/`.otf` na pasta,
adicione o nome no catálogo e apague `fontes/perfis.json`. Fontes `.ttf/.otf`
não vão para o git.

## Créditos e licenças de terceiros

- Detector: [ogkalu/comic-text-and-bubble-detector](https://huggingface.co/ogkalu/comic-text-and-bubble-detector) (Apache-2.0)
- Remoção de texto: LaMa via [simple-lama-inpainting](https://github.com/enesmsahin/simple-lama-inpainting)
- Fontes: Google Fonts (SIL OFL / Apache-2.0), baixadas pelo script
- Ideia e arquitetura de referência: FrankYomik (AGPL-3.0)
