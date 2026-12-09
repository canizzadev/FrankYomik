#!/bin/zsh
# Baixa as fontes livres (OFL / Apache) do catálogo padrão, direto do Google Fonts.
cd "$(dirname "$0")"
G=https://raw.githubusercontent.com/google/fonts/main
for f in \
  ofl/comicneue/ComicNeue-Bold.ttf ofl/comicneue/ComicNeue-BoldItalic.ttf \
  ofl/comicrelief/ComicRelief-Bold.ttf ofl/shortstack/ShortStack-Regular.ttf \
  ofl/kalam/Kalam-Bold.ttf ofl/patrickhand/PatrickHand-Regular.ttf \
  ofl/gochihand/GochiHand-Regular.ttf ofl/architectsdaughter/ArchitectsDaughter-Regular.ttf \
  apache/permanentmarker/PermanentMarker-Regular.ttf ofl/caveatbrush/CaveatBrush-Regular.ttf \
  ofl/knewave/Knewave-Regular.ttf ofl/sedgwickavedisplay/SedgwickAveDisplay-Regular.ttf \
  apache/rocksalt/RockSalt-Regular.ttf ofl/bangers/Bangers-Regular.ttf \
  apache/luckiestguy/LuckiestGuy-Regular.ttf ofl/titanone/TitanOne-Regular.ttf \
  ofl/lilitaone/LilitaOne-Regular.ttf ofl/barlow/Barlow-SemiBold.ttf \
  ofl/rajdhani/Rajdhani-SemiBold.ttf ofl/chakrapetch/ChakraPetch-SemiBold.ttf \
  ofl/creepster/Creepster-Regular.ttf; do
  [ -f "$(basename $f)" ] || curl -sfL -o "$(basename $f)" "$G/$f" || echo "falhou: $f"
done
echo "ok"
