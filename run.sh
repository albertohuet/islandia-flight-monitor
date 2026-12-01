#!/bin/bash
# REFORÇO no Mac (11h, 15h, 19h): a coleta principal roda no GitHub às 8h; aqui só completa o que faltou.
# Uso manual: ./run.sh [--forcar] [argumentos do monitor.run]
cd "$(dirname "$0")"
set -a; source .env; set +a
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
HOJE=$(date +%F)
MARCA=logs/ultima_rodada.txt
LOG="logs/rodada-$HOJE.log"

# Rodada antiga pendurada? (25/11/2026 uma ficou presa 5 dias) -> encerra.
for pid in $(pgrep -f "python.*-m monitor.run"); do
  idade=$(ps -o etime= -p "$pid" | tr -d ' ')
  echo "=== $(date '+%F %T') encerrando rodada antiga pendurada (pid $pid, $idade)" >> "$LOG"
  kill "$pid" 2>/dev/null; sleep 5; kill -9 "$pid" 2>/dev/null
done
pkill -f "playwright_chromiumdev_profile" 2>/dev/null

if [ "$1" = "--forcar" ]; then shift
elif [ "$#" -eq 0 ] && [ "$(cat "$MARCA" 2>/dev/null)" = "$HOJE" ]; then
  echo "$(date '+%F %T') já rodou hoje, pulando"; exit 0
fi
echo "=== $(date '+%F %T') início $*" >> "$LOG"
# caffeinate -i: o Mac não dorme por inatividade enquanto a coleta roda
caffeinate -i .venv/bin/python -m monitor.run --so-faltantes "$@" >> "$LOG" 2>&1
STATUS=$?
echo "=== $(date '+%F %T') fim (status $STATUS)" >> "$LOG"
# só marca o dia como feito se a rodada terminou (0 = ok, 1 = rodou mas sem preços)
if [ "$#" -eq 0 ] && { [ $STATUS -eq 0 ] || [ $STATUS -eq 1 ]; }; then echo "$HOJE" > "$MARCA"; fi
find logs -name 'rodada-*.log' -mtime +30 -delete
exit $STATUS
