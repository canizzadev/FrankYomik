#!/bin/zsh
# Monta a extensão p/ Chrome/Edge/Brave (computador) em dist/chrome/.
# Usa os MESMOS arquivos da extensão do Firefox; só o manifesto muda (Manifest V3).
# Depois: chrome://extensions → ligar "Modo do desenvolvedor" →
# "Carregar sem compactação" → escolher a pasta dist/chrome.
set -e
cd "$(dirname "$0")/.."
rm -rf dist/chrome && mkdir -p dist/chrome
cp extensao/background.js extensao/content.js extensao/popup.html extensao/popup.js dist/chrome/
cp -R extensao/icones dist/chrome/
# versão sempre igual à do Firefox
python3 - <<'PY'
import json
ff = json.load(open("extensao/manifest.json"))
ch = json.load(open("extensao-chrome/manifest.json"))
ch["version"] = ff["version"]; ch["description"] = ff["description"]
json.dump(ch, open("dist/chrome/manifest.json", "w"), ensure_ascii=False, indent=2)
PY
echo "pronto: $(pwd)/dist/chrome"
