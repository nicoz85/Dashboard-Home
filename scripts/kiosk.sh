#!/usr/bin/env bash
# Apre la dashboard a tutto schermo in Chromium (modalita' kiosk).
# Solo da collegamento sul desktop: niente avvio automatico al boot o
# al login. Se il backend non risponde, questo script lo ripara da
# solo (servizio ricreato e avviato ora, senza abilitarlo al boot;
# in ultimo avvio diretto) invece di aprire Chromium su una pagina
# morta "non si collega".
set -uo pipefail
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
URL="${DASHBOARD_URL:-http://127.0.0.1:8767}"
SERVICE="dashboard-home"

health_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fs --max-time 2 "$URL/api/health" >/dev/null 2>&1
  else
    python3 - "$URL" <<'PY' >/dev/null 2>&1
import sys, urllib.request
urllib.request.urlopen(sys.argv[1] + "/api/health", timeout=2).read()
PY
  fi
}

wait_health() {
  local waited=0
  while [ "$waited" -lt "$1" ]; do
    if health_ok; then return 0; fi
    sleep 1
    waited=$((waited + 1))
  done
  health_ok
}

strip_autostart_file() {
  local file="$1"
  [ -f "$file" ] || return 0
  grep -v -e "Dashboard-Home/scripts/kiosk.sh" \
          -e "dashboard-home-kiosk" "$file" > "$file.tmp" 2>/dev/null || true
  mv "$file.tmp" "$file" 2>/dev/null || rm -f "$file.tmp"
}

remove_autostart() {
  rm -f "$HOME/.config/autostart/dashboard-home-kiosk.desktop"
  strip_autostart_file "$HOME/.config/labwc/autostart"
  strip_autostart_file "$HOME/.config/lxsession/LXDE-pi/autostart"
  strip_autostart_file "$HOME/.config/wayfire.ini"
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable "$SERVICE.service" >/dev/null 2>&1 || true
  fi
}

write_unit() {
  local unit_dir="$HOME/.config/systemd/user"
  local python_bin
  python_bin="$(command -v python3 || echo /usr/bin/python3)"
  mkdir -p "$unit_dir" || return 1
  cat > "$unit_dir/$SERVICE.service" <<EOF
[Unit]
Description=Dashboard Home (backend locale)
After=network-online.target

[Service]
WorkingDirectory=$PROJECT_DIR
ExecStart=$python_bin $PROJECT_DIR/app/server.py
Restart=on-failure
RestartSec=3
KillMode=process

[Install]
WantedBy=default.target
EOF
}

start_backend() {
  if health_ok; then return 0; fi
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user start "$SERVICE.service" >/dev/null 2>&1 || true
    if wait_health 10; then return 0; fi
    if write_unit; then
      systemctl --user daemon-reload >/dev/null 2>&1 || true
      systemctl --user disable "$SERVICE.service" >/dev/null 2>&1 || true
      systemctl --user restart "$SERVICE.service" >/dev/null 2>&1 || true
      if wait_health 15; then return 0; fi
    fi
  fi
  mkdir -p "$PROJECT_DIR/data" 2>/dev/null || true
  (cd "$PROJECT_DIR" && nohup python3 app/server.py \
      >> "$PROJECT_DIR/data/backend.log" 2>&1 &) >/dev/null 2>&1 || true
  wait_health 15
}

remove_autostart

BROWSER=""
for candidate in chromium-browser chromium google-chrome; do
  if command -v "$candidate" >/dev/null 2>&1; then BROWSER="$candidate"; break; fi
done
if [ -z "$BROWSER" ]; then
  echo "Chromium non trovato. Installalo con: sudo apt install chromium-browser" >&2
  exit 1
fi

if ! start_backend; then
  MESSAGE="Dashboard Home non si collega: il programma sul Raspberry non e' partito. Tocca il collegamento Aggiorna Dashboard Home sul desktop; se non basta, riavvia il Raspberry e tocca di nuovo Dashboard Home. Dettagli in data/backend.log nella cartella Dashboard-Home."
  echo "$MESSAGE" >&2
  if command -v zenity >/dev/null 2>&1; then
    zenity --error --title="Dashboard Home" --text="$MESSAGE" \
      --ok-label="Chiudi" 2>/dev/null || true
  fi
  exit 1
fi

if [ -n "${DISPLAY:-}" ] && command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset -dpms || true
  xset s noblank || true
fi

# Profilo dedicato: se Chromium e' gia' aperto (per esempio dal desktop),
# senza un profilo separato la nuova finestra eredita quella esistente e
# --kiosk viene ignorato, con la dashboard non a tutto schermo.
PROFILE_DIR="$HOME/.config/dashboard-home/chromium"
mkdir -p "$PROFILE_DIR"

exec "$BROWSER" \
  --kiosk \
  --user-data-dir="$PROFILE_DIR" \
  --password-store=basic \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --overscroll-history-navigation=0 \
  --check-for-update-interval=31536000 \
  --app="$URL"
