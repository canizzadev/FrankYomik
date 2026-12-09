#!/bin/zsh
# Liga o servidor do tradutor (porta 8765, acessível pelo Tailscale).
# "caffeinate -i" impede o Mac de dormir enquanto o servidor estiver ligado
# (a tela pode apagar normalmente).
cd "$(dirname "$0")/servidor"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1  # modelos já baixados: nada de consultar a internet ao ligar
exec /usr/bin/caffeinate -i uv run uvicorn servidor_http:app --host 0.0.0.0 --port 8765 --log-level warning --no-access-log
