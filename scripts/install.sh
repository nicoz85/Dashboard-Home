#!/usr/bin/env bash
# Installa la dashboard su Raspberry Pi OS.
# Idempotente: si può rilanciare senza perdere configurazione o attività.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

echo "== Dashboard Home: installazione in $PROJECT_DIR"

command -v python3 >/dev/null || { echo "Python 3 non trovato." >&2; exit 1; }
python3 - <<'PY'
import sys
if sys.version_info < (3, 9):
    raise SystemExit("Serve Python 3.9 o successivo (Raspberry Pi OS recente va bene).")
PY

# 1) Configurazione locale (mai sovrascritta se esiste già)
if [ ! -f config.json ]; then
  cp config.example.json config.json
  echo "Creato config.json dai valori di esempio (Como, Europe/Rome, dati demo)."
else
  echo "config.json esistente: lo lascio com'è."
fi
mkdir -p data

# 2) Servizio systemd utente per il backend
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/dashboard-home.service" <<EOF
[Unit]
Description=Dashboard Home (backend locale)
After=network-online.target

[Service]
WorkingDirectory=$PROJECT_DIR
ExecStart=/usr/bin/python3 $PROJECT_DIR/app/server.py
Restart=on-failure
RestartSec=3
# Solo il processo principale: un aggiornamento avviato dal touch
# (systemd-run o distaccato) non deve morire col riavvio del servizio.
KillMode=process

[Install]
WantedBy=default.target
EOF

# Disabilitato al boot, avviato solo ora e in futuro dal collegamento
# sul desktop. Se l'avvio ora fallisce, l'installazione continua lo
# stesso: i collegamenti devono esistere per poter riprovare dal touch
# (kiosk.sh ripara il servizio da solo).
systemctl --user daemon-reload >/dev/null 2>&1 || true
systemctl --user disable dashboard-home.service >/dev/null 2>&1 || true
systemctl --user restart dashboard-home.service >/dev/null 2>&1 || true
for _ in $(seq 1 15); do
  if curl -fs --max-time 2 http://127.0.0.1:8767/api/health >/dev/null 2>&1; then break; fi
  sleep 1
done
if curl -fs --max-time 2 http://127.0.0.1:8767/api/health >/dev/null 2>&1; then
  echo "Servizio dashboard-home avviato ora, senza avvio automatico, su http://127.0.0.1:8767"
else
  echo "Attenzione: il servizio non risponde ancora su http://127.0.0.1:8767/api/health"
  echo "I collegamenti sul desktop vengono creati lo stesso: tocca Dashboard Home per riprovare."
fi


# 3) Niente avvio automatico: si lancia dal collegamento sul desktop,
# cosi' sullo stesso Raspberry si puo' scegliere quale dashboard aprire.
chmod +x scripts/*.sh
rm -f "$HOME/.config/autostart/dashboard-home-kiosk.desktop"
for autostart_file in "$HOME/.config/labwc/autostart" \
                      "$HOME/.config/lxsession/LXDE-pi/autostart" \
                      "$HOME/.config/wayfire.ini"; do
  if [ -f "$autostart_file" ]; then
    grep -v -e "Dashboard-Home/scripts/kiosk.sh" \
            -e "dashboard-home-kiosk" "$autostart_file" > "$autostart_file.tmp" || true
    mv "$autostart_file.tmp" "$autostart_file"
  fi
done

# 3b) Collegamento sul desktop per lanciare la dashboard dal touch,
# senza terminale (utile dopo essere usciti dal kiosk con i tre puntini).
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_DIR/Dashboard-Home.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dashboard Home
Comment=Apri la dashboard a tutto schermo
Exec=/bin/bash $PROJECT_DIR/scripts/kiosk.sh
Icon=chromium-browser
Terminal=false
Categories=Utility;
EOF
chmod +x "$DESKTOP_DIR/Dashboard-Home.desktop"
gio set "$DESKTOP_DIR/Dashboard-Home.desktop" metadata::trusted true 2>/dev/null || true
cat > "$DESKTOP_DIR/Aggiorna-Dashboard-Home.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Aggiorna Dashboard Home
Comment=Scarica l'ultima versione da GitHub e riapri la dashboard
Exec=/bin/bash $PROJECT_DIR/scripts/update-desktop.sh
Icon=system-software-update
Terminal=false
Categories=Utility;
EOF
chmod +x "$DESKTOP_DIR/Aggiorna-Dashboard-Home.desktop"
gio set "$DESKTOP_DIR/Aggiorna-Dashboard-Home.desktop" metadata::trusted true 2>/dev/null || true
echo "Collegamenti 'Dashboard Home' e 'Aggiorna Dashboard Home' creati sul desktop."

# 4) Permessi retroilluminazione per lo standby serale (20:00 -> tocco).
# Senza questa regola la dashboard usa solo la schermata nera software.
if [ -d /sys/class/backlight ] && [ -n "$(ls /sys/class/backlight 2>/dev/null)" ]; then
  if echo 'SUBSYSTEM=="backlight", ACTION=="add|change", RUN+="/bin/chgrp video /sys/class/backlight/%k/brightness /sys/class/backlight/%k/bl_power", RUN+="/bin/chmod 664 /sys/class/backlight/%k/brightness /sys/class/backlight/%k/bl_power"' \
      | sudo tee /etc/udev/rules.d/99-dashboard-backlight.rules >/dev/null 2>&1; then
    sudo udevadm control --reload-rules 2>/dev/null || true
    sudo udevadm trigger --subsystem-match=backlight 2>/dev/null || true
    sudo usermod -aG video "$USER" 2>/dev/null || true
    echo "Permessi retroilluminazione impostati (gruppo video; attivi dal prossimo login)."
  else
    echo "Nota: permessi retroilluminazione non impostati; lo standby usera' la schermata nera software."
  fi
fi

if ! command -v chromium-browser >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
  echo "Attenzione: Chromium non trovato. Installalo con:"
  echo "  sudo apt update && sudo apt install -y chromium-browser"
fi

echo
echo "Installazione completata."
echo "- Niente avvio automatico: tocca il collegamento Dashboard Home sul desktop."
echo "  Da terminale, in alternativa:"
echo "    bash $PROJECT_DIR/scripts/kiosk.sh"
echo "- Per aggiornare in futuro basta:"
echo "    bash $PROJECT_DIR/scripts/update.sh"
