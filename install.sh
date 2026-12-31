#!/bin/sh
# Instala las skills de este repo y la base de agentlog.
# Uso: ./install.sh [--backfill]   (--backfill ingiere los transcripts que ya existen)
set -eu
REPO=$(cd "$(dirname "$0")" && pwd)
SKILLS="autoloop agentlog plan-splits commit split-prs"

link() {  # link <destino> <enlace>: no pisa archivos ni carpetas reales
  if [ -L "$2" ]; then ln -sfn "$1" "$2"
  elif [ -e "$2" ]; then echo "omitido: $2 ya existe y no es un enlace" >&2; return 0
  else ln -s "$1" "$2"; fi
  echo "enlace: $2 -> $1"
}

mkdir -p "$HOME/.claude/skills" "$HOME/.claude/agentlog" "$HOME/.claude/autoloop"
for s in $SKILLS; do link "$REPO/$s" "$HOME/.claude/skills/$s"; done
if [ -d "$HOME/.agents/skills" ]; then  # Codex y otros agentes
  for s in $SKILLS; do link "$HOME/.claude/skills/$s" "$HOME/.agents/skills/$s"; done
fi
link "$REPO/agentlog/scripts/agentlog.py" "$HOME/.claude/agentlog/agentlog.py"

# Base SQLite en ~/.claude/agentlog/agentlog.db (o $AGENTLOG_DB) + hooks en ~/.claude/settings.json
python3 "$HOME/.claude/agentlog/agentlog.py" init
if [ "${1:-}" = "--backfill" ]; then python3 "$HOME/.claude/agentlog/agentlog.py" backfill; fi
