#!/bin/bash
# L'equivalente Mac dell'attività di Windows: ogni 5 minuti esegue `run-due` (pubblica i post arrivati all'orario).
#   ./scripts/install-mac-agent.sh             installa
#   (l'app installata passa: --engine <motore incluso nell'app>)
#   ./scripts/install-mac-agent.sh --dry-run   mostra cosa installerebbe
#   ./scripts/install-mac-agent.sh --remove    rimuove
set -euo pipefail
label="it.repertica.instagram.publisher"
plist="$HOME/Library/LaunchAgents/$label.plist"
engine=""
if [ "${1:-}" = "--engine" ]; then
  engine="$2"
  shift 2
fi

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  rm -f "$plist"
  echo "Controllo periodico rimosso."
  exit 0
fi

# Un percorso può contenere & o <: nel file XML vanno scritti in forma protetta.
xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

if [ -n "$engine" ]; then
  root="$(dirname "$engine")"
  program="    <string>$(xml "$engine")</string>"
else
  root="$(cd "$(dirname "$0")/.." && pwd)"
  python="$root/.venv/bin/python"
  if [ ! -x "$python" ]; then
    echo "Prima esegui ./scripts/setup-mac.sh" >&2
    exit 1
  fi
  program="    <string>$(xml "$python")</string>
    <string>-m</string>
    <string>repertica_instagram</string>"
fi

content="<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array>
$program
    <string>run-due</string>
  </array>
  <key>WorkingDirectory</key><string>$(xml "$root")</string>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><true/>
</dict>
</plist>"

if [ "${1:-}" = "--dry-run" ]; then
  echo "$content"
  exit 0
fi

mkdir -p "$HOME/Library/LaunchAgents"
printf '%s\n' "$content" > "$plist"
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Controllo periodico installato: gira ogni 5 minuti mentre sei collegato al Mac."
