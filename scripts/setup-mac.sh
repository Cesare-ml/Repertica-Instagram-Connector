#!/bin/bash
# Prepara il motore su un Mac (serve Python 3.11 o più recente, da python.org o Homebrew).
# Dalla cartella del progetto:  ./scripts/setup-mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."

python=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "Serve Python 3.11 o più recente: installalo da python.org e riprova." >&2
  exit 1
fi

[ -x .venv/bin/python ] || "$python" -m venv .venv
.venv/bin/python -m pip install -e .
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
fi

echo
echo "Motore pronto. Passi successivi, dal tuo Terminale (mai da una chat):"
echo "  .venv/bin/python -m repertica_instagram connect        (Instagram)"
echo "  .venv/bin/python -m repertica_instagram connect-r2     (immagini)"
echo "  ./scripts/install-mac-agent.sh                         (controllo ogni 5 minuti)"
