#!/bin/zsh
# Stały proces demo Risk Minera na localhost (za tunelem Cloudflare z Access).
# Uruchamiany w tmux: tmux new-window -d -t hackn -n app-auto02 "<ten skrypt>"
# Pętla podnosi aplikację po awarii. Osobna baza demo, żeby kliknięcia nie mieszały się z bazą roboczą.
set -u
cd "$(dirname "$0")/.." || exit 1
PORT="${PORT:-8002}"
LIVE_DB="${LIVE_DB:-$PWD/data/riskminer-live.sqlite}"
if [[ ! -f "$LIVE_DB" ]]; then
  if [[ -f data/riskminer.sqlite ]]; then
    sqlite3 data/riskminer.sqlite ".backup '$LIVE_DB'"
  else
    RISKMINER_DB="$LIVE_DB" uv run python -m riskminer demo
  fi
fi
while true; do
  echo "$(date '+%F %T') start Risk Miner na 127.0.0.1:$PORT, baza $LIVE_DB"
  RISKMINER_DB="$LIVE_DB" uv run streamlit run app.py \
    --server.address 127.0.0.1 --server.port "$PORT" --server.headless true \
    --browser.gatherUsageStats false
  echo "$(date '+%F %T') aplikacja zakończyła działanie, restart za 5 s"
  sleep 5
done
