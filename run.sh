#!/bin/bash
# Rodada diária do monitor (chamada pelo agendador do macOS às 9h).
# Uso manual: ./run.sh [--forcar] [argumentos do monitor.run]
cd "$(dirname "$0")"
set -a; source .env; set +a
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
HOJE=$(date +%F)
MARCA=logs/ultima_rodada.txt
if [ "$1" = "--forcar" ]; then shift
elif [ "$#" -eq 0 ] && [ "$(cat "$MARCA" 2>/dev/null)" = "$HOJE" ]; then
  echo "$(date '+%F %T') já rodou hoje, pulando"; exit 0
fi
LOG="logs/rodada-$HOJE.log"
echo "=== $(date '+%F %T') início $*" >> "$LOG"
.venv/bin/python -m monitor.run "$@" >> "$LOG" 2>&1
STATUS=$?
echo "=== $(date '+%F %T') fim (status $STATUS)" >> "$LOG"
[ "$#" -eq 0 ] && echo "$HOJE" > "$MARCA"
find logs -name 'rodada-*.log' -mtime +30 -delete
exit $STATUS
