#!/usr/bin/env python3
"""Backend locale della dashboard: solo libreria standard Python.

Uso:
    python3 app/server.py [--config config.json] [--port 8767]

Ascolta di default su 127.0.0.1: la dashboard è visibile solo dal Pi stesso.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.calendar_data import group_events_by_day
from app.connectivity import ConnectivityService
from app.config import (PROJECT_ROOT, apply_settings, editable_settings,
                        load_config, public_config, sanitized_backup, save_local_config)
from app.display import DisplayControl
from app.full_backup import (MAX_RESTORE_BYTES, backup_filename,
                             build_full_backup, restore_full_backup,
                             write_private_json)
from app.holidays import italian_holidays
from app.home_data import HomeDataService
from app.sky import SkyService
from app.stars import StarsService
from app.google_integration import GoogleNotConfigured, fetch_google_events, google_status
from app.tasks import TaskStore
from app.update_runner import is_running as update_is_running
from app.update_runner import launch_update, read_status as read_update_status
from app.weather import WeatherService

STATIC_DIR = PROJECT_ROOT / "static"


class Dashboard:
    def __init__(self, config: dict, data_dir: Path | None = None,
                 config_path: Path | None = None,
                 home_dir: Path | None = None):
        self.config = config
        self.config_path = (Path(config_path).expanduser()
                            if config_path else PROJECT_ROOT / "config.json")
        self.home_dir = Path(home_dir) if home_dir else Path.home()
        data_dir = data_dir or Path(os.environ.get("DASHBOARD_DATA_DIR", PROJECT_ROOT / "data"))
        self.tasks = TaskStore(data_dir / "tasks.json")
        self.weather = WeatherService(config)
        self.connectivity = ConnectivityService()
        self.home = HomeDataService(config)
        self.sky = SkyService(config)
        self.stars = StarsService(config)
        self.data_dir = data_dir
        self.display = DisplayControl(data_dir)

    def calendar(self) -> dict:
        message = None
        if self.config.get("google", {}).get("enabled"):
            try:
                source, events = "google", fetch_google_events(self.config)
            except GoogleNotConfigured as exc:
                source, events, message = "google-not-connected", [], str(exc)
        else:
            # Niente dati demo: se Google non e' collegato, il calendario
            # resta vuoto e lo dichiara, cosi' una perdita di connessione
            # si vede subito invece di essere mascherata.
            source, events = "none", []
            message = "Google non collegato"
        # Festività italiane calcolate in locale, come calendario a sé:
        # compaiono anche senza Google e il filtro può nasconderle.
        # Se l'account Google ha già il suo calendario festività, si
        # disattivano con display.show_italian_holidays: false.
        if self.config.get("display", {}).get("show_italian_holidays", True):
            today = datetime.now(ZoneInfo(self.config.get("timezone") or "Europe/Rome")).date()
            # Finestra di tre mesi: abbastanza per vedere la prossima
            # festività senza riempire l'agenda di un anno intero.
            events = events + italian_holidays(
                today, today + timedelta(days=90),
                self.config.get("display", {}).get("local_holidays"))
        payload = self._calendar_payload(source, events)
        if message:
            payload["message"] = message
        return payload

    def _calendar_payload(self, source: str, events: list[dict]) -> dict:
        # Elenco dei calendari presenti, per il filtro "Tutti / solo questo"
        # nella pagina Calendario. L'ID resta stabile anche se due calendari
        # hanno lo stesso nome.
        calendars, seen = [], set()
        for event in events:
            cal_id = event.get("calendar_id") or event.get("calendar") or ""
            if cal_id and cal_id not in seen:
                seen.add(cal_id)
                calendars.append({"id": cal_id,
                                  "name": event.get("calendar") or cal_id})
        calendars.sort(key=lambda c: c["name"].lower())
        events = sorted(events, key=lambda e: (str(e.get("start", "")),
                                               e.get("title", "")))
        return {"source": source, "events": events, "calendars": calendars,
                "days": group_events_by_day(events, self.config.get("timezone") or "Europe/Rome")}

    def version(self) -> str:
        """Versione installata: commit Git corto e data, es. '0494ff1 · 2026-12-25'."""
        try:
            out = subprocess.run(
                ["git", "-C", str(PROJECT_ROOT), "log", "-1",
                 "--format=%h · %cs"],
                capture_output=True, text=True, timeout=5)
            text = out.stdout.strip()
            return text if out.returncode == 0 and text else "versione sconosciuta"
        except (OSError, subprocess.TimeoutExpired):
            return "versione sconosciuta"

    def update_status(self, force: bool = False) -> dict:
        """Controllo aggiornamenti discreto: confronto con GitHub.

        Cache di un giorno su file locale: niente richieste continue.
        Solo informazione in Config, mai popup o avvisi in home.
        """
        import time as _time
        cache_path = self.data_dir / "update-check.json"
        if not force:
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if _time.time() - float(cached.get("checked_at", 0)) < 24 * 3600:
                    return cached["result"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        def git(*args):
            out = subprocess.run(["git", "-C", str(PROJECT_ROOT), *args],
                                 capture_output=True, text=True, timeout=10)
            return out.stdout.strip() if out.returncode == 0 else ""
        local = git("rev-parse", "HEAD")
        remote_line = git("ls-remote", "origin", "main")
        remote = remote_line.split()[0] if remote_line else ""
        if not local or not remote:
            result = {"available": None, "ok": False,
                      "message": "Controllo aggiornamenti non riuscito: "
                                 "GitHub non raggiungibile o copia locale "
                                 "senza Git. Riprova più tardi."}
        elif local == remote:
            result = {"available": False, "ok": True,
                      "message": f"Dashboard aggiornata (versione {local[:7]})."}
        else:
            result = {"available": True, "ok": True,
                      "message": "Aggiornamento disponibile su GitHub. "
                                 "Quando vuoi, tocca il pulsante di "
                                 "aggiornamento qui sotto: vedrai le fasi "
                                 "e l'esito senza uscire dalla dashboard."}
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(
                {"checked_at": _time.time(), "result": result},
                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return result

    def update_run_status(self) -> dict:
        """Fase/esito dell'ultimo aggiornamento + ultime righe di registro."""
        return read_update_status(self.data_dir)

    def start_update(self) -> dict:
        """Avvia l'aggiornamento fuori dal servizio, con stato visibile."""
        if update_is_running(self.data_dir):
            current = self.update_run_status()
            return {"ok": True, "running": True,
                    "message": "Aggiornamento gia' in corso: "
                               + current.get("message", ""),
                    "status": current}
        check = self.update_status(force=True)
        if not check.get("available"):
            return {"ok": False, "running": False,
                    "message": check.get("message", "Nessun aggiornamento."),
                    "status": self.update_run_status()}
        port = int(self.config.get("server", {}).get("port", 8767))
        try:
            launched = launch_update(PROJECT_ROOT, self.data_dir, port)
        except OSError as exc:
            from app.update_runner import write_status
            message = ("Aggiornamento non avviato: non riesco a far "
                       "partire lo script sul Raspberry. Esci al desktop "
                       "e tocca «Aggiorna Dashboard Home», poi "
                       "riapri la dashboard e controlla qui la versione.")
            write_status(self.data_dir, "error", message, ok=False,
                         error=f"{message} ({exc})")
            return {"ok": False, "running": False, "message": message,
                    "status": self.update_run_status()}
        return {"ok": True, "running": True, "mode": launched["mode"],
                "message": "Aggiornamento avviato: segui le fasi qui "
                           "sotto, non chiudere la dashboard.",
                "status": self.update_run_status()}

    def backup(self, restore: bool) -> dict:
        """Backup locale senza segreti: file in home e copia in data/.

        Mai su GitHub: resta solo su questo Raspberry. La chiave
        e le coordinate precise non sono incluse e vanno reinserite.
        """
        import os as _os
        name = "backup-dashboard-home.json" if "8767" in str(
            self.config.get("server", {}).get("port", "")) else "backup-dashboard.json"
        home_file = self.home_dir / name
        data_file = self.data_dir / "backup-configurazione.json"
        if not restore:
            payload = sanitized_backup(self.config)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            home_file.parent.mkdir(parents=True, exist_ok=True)
            for target in (data_file, home_file):
                target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
                try:
                    _os.chmod(target, 0o600)
                except OSError:
                    pass
            return {"ok": True, "message":
                    f"Configurazione salvata in {home_file} (solo su questo "
                    "Raspberry, senza chiavi né coordinate precise). "
                    "Non metterla su GitHub."}
        source = data_file if data_file.exists() else home_file
        if not source.exists():
            return {"ok": False, "message":
                    "Nessun backup trovato: prima tocca Salva configurazione."}
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            restored = payload.get("configurazione") if isinstance(payload, dict) else None
            if not isinstance(restored, dict):
                raise ValueError
        except (OSError, ValueError, json.JSONDecodeError):
            return {"ok": False, "message": "Backup non leggibile: non ho cambiato niente."}
        from app.config import deep_merge
        merged = deep_merge(self.config, restored)
        self.config.clear(); self.config.update(merged)
        save_local_config(self.config, self.config_path)
        return {"ok": True, "message":
                "Configurazione ripristinata dal backup. Chiavi e "
                "coordinate precise, se servono, vanno reinserite."}

    def full_backup_download(self) -> tuple[str, bytes, Path]:
        """Backup completo: file scaricabile + copia nella home.

        Il kiosk puo' non mostrare dove salva il download, quindi una
        copia identica resta sempre nella cartella personale col
        percorso dichiarato a schermo. Permessi 600: puo' contenere
        chiavi e dati personali, mai su GitHub.
        """
        from datetime import datetime as _dt
        tz = ZoneInfo(self.config.get("timezone") or "Europe/Rome")
        when = _dt.now(tz)
        payload = build_full_backup(self.config, tasks=self.tasks.list(),
                                    data_dir=self.data_dir,
                                    version=self.version(), when=when,
                                    home_dir=self.home_dir)
        filename = backup_filename(when)
        home_file = write_private_json(self.home_dir / filename, payload)
        body = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
                ).encode("utf-8")
        return filename, body, home_file

    def restore_full(self, payload) -> dict:
        result = restore_full_backup(
            payload, current_config=self.config, data_dir=self.data_dir,
            config_path=self.config_path, home_dir=self.home_dir)
        # Aggiorna in posto: i servizi tengono lo stesso riferimento.
        self.config.clear()
        self.config.update(result.pop("config"))
        result.pop("tasks", None)
        return result

    def restore_full_from_home(self) -> dict:
        candidates = sorted(
            self.home_dir.glob("backup-completo-dashboard-home-*.json"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0)
        if not candidates:
            return {"ok": False, "message":
                    "Nessuna copia del backup completo trovata nella "
                    f"cartella personale ({self.home_dir}): copia prima "
                    "il file li' (chiavetta USB) oppure usa "
                    "\"Ripristina da backup\" e scegli il file."}
        source = candidates[-1]
        try:
            if source.stat().st_size > MAX_RESTORE_BYTES:
                raise ValueError("file troppo grande")
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {"ok": False, "message":
                    f"La copia {source.name} non e' leggibile: "
                    "non ho cambiato niente."}
        result = self.restore_full(payload)
        result["message"] = f"Da {source}: " + result["message"]
        return result


    def state(self) -> dict:
        tz = ZoneInfo(self.config.get("timezone") or "Europe/Rome")
        # Sezioni in parallelo e isolate: una fonte lenta o rotta non
        # deve far sembrare morta tutta la dashboard. In sequenza i
        # timeout meteo/aria/lago/cielo superavano l'attesa frontend.
        sections = {
            "weather": (self.weather.get,
                        {"available": False, "stale": True, "days": []}),
            "calendar": (self.calendar,
                         {"source": "none", "events": [],
                          "calendars": [], "days": []}),
            "tasks": (self.tasks.list, []),
            "air": (self.home.air, {"available": False, "stale": True}),
            "lake": (self.home.lake, {"available": False, "stale": True}),
            "webcams": (self.home.webcams, []),
            "sky": (self.sky.sky, {"available": False}),
            "stars": (self.stars.stars, {"available": False}),
            "google": (lambda: google_status(self.config), {}),
        }
        def load(item):
            _name, (fn, fallback) = item
            try:
                return fn()
            except Exception:
                return fallback
        with ThreadPoolExecutor(max_workers=len(sections)) as pool:
            values = list(pool.map(load, sections.items()))
        return {"now": datetime.now(tz).isoformat(),
                "config": public_config(self.config),
                **dict(zip(sections, values))}


def make_handler(dashboard: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        server_version = "DashboardHome/0.1"

        def log_message(self, fmt, *args):  # log essenziali, niente rumore
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        # --- risposte helper -------------------------------------------------
        def send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 65536:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def read_backup_upload(self):
            """Corpo grezzo del file di backup scelto dal touch."""
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_RESTORE_BYTES:
                raise ValueError(
                    "File di backup vuoto o troppo grande: "
                    "non ho cambiato niente.")
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError(
                    "Il file scelto non e' un backup JSON leggibile: "
                    "non ho cambiato niente.")

        # --- GET -------------------------------------------------------------
        def do_GET(self):
            try:
                return self._do_get()
            except Exception:
                # Mai connessione caduta senza risposta: il frontend
                # deve poter mostrare l'avviso e riprovare.
                try:
                    return self.send_json(
                        {"error": "Dashboard non risponde"}, 500)
                except Exception:
                    return None

        def _do_get(self):
            path = urlparse(self.path).path
            if path == "/api/health":
                return self.send_json({"ok": True})
            if path == "/api/update/status":
                return self.send_json(dashboard.update_run_status())
            if path == "/api/online":
                return self.send_json(dashboard.connectivity.online())
            if path == "/api/settings":
                return self.send_json({"settings": editable_settings(dashboard.config),
                                       "version": dashboard.version()})
            if path == "/api/state":
                return self.send_json(dashboard.state())
            if path == "/api/weather":
                return self.send_json(dashboard.weather.get())
            if path == "/api/calendar":
                return self.send_json(dashboard.calendar())
            if path == "/api/tasks":
                return self.send_json({"tasks": dashboard.tasks.list()})
            if path in ("/", "/index.html"):
                return self.serve_file(STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                candidate = (STATIC_DIR / path.removeprefix("/static/")).resolve()
                if STATIC_DIR.resolve() in candidate.parents and candidate.is_file():
                    return self.serve_file(candidate)
            return self.send_json({"error": "Non trovato"}, 404)

        def serve_file(self, file_path: Path):
            body = file_path.read_bytes()
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        # --- scritture attività ---------------------------------------------
        def do_POST(self):
            path = urlparse(self.path).path
            try:
                if path == "/api/check/air":
                    air = dashboard.home.air(force=True)
                    if air.get("available") and not air.get("stale"):
                        return self.send_json({"ok": True, "message":
                            f"Aria funziona: indice {air.get('aqi')} "
                            f"({str(air.get('aqi_label','')).lower()}), "
                            f"UV {air.get('uv')} (Open-Meteo CAMS)."})
                    return self.send_json({"ok": False, "message":
                        "Aria non aggiornata: fonte non raggiungibile ora."})
                if path == "/api/check/lake":
                    lake = dashboard.home.lake(force=True)
                    if lake.get("available") and not lake.get("stale"):
                        return self.send_json({"ok": True, "message":
                            f"Livello lago funziona: {lake.get('level_cm')} cm "
                            f"a {lake.get('station')} (ARPA Lombardia)."})
                    return self.send_json({"ok": False, "message":
                        "Livello lago non aggiornato: fonte ARPA non raggiungibile ora."})
                if path == "/api/check/webcam":
                    return self.send_json(dashboard.home.check_webcam())
                if path == "/api/check/update":
                    return self.send_json(dashboard.update_status(force=True))
                if path == "/api/check/weather":
                    weather = dashboard.weather.get(force=True)
                    place = dashboard.config.get("location_name", "")
                    if weather.get("available") and not weather.get("stale"):
                        temp = weather.get("temperature")
                        temp_text = f"{round(temp)}°" if temp is not None else "—°"
                        return self.send_json({"ok": True, "message":
                            f"Meteo funziona: {place} {temp_text}, "
                            f"{str(weather.get('label', '')).lower()} "
                            f"(dati Open-Meteo appena scaricati)."})
                    if weather.get("available"):
                        return self.send_json({"ok": False, "message":
                            "Meteo non aggiornato: Open-Meteo non "
                            "raggiungibile, mostro l'ultimo dato salvato."})
                    return self.send_json({"ok": False, "message":
                        "Meteo non disponibile: Open-Meteo non "
                        "raggiungibile (rete assente o servizio giù)."})
                if path == "/api/update/run":
                    # Lo script gira fuori da questo servizio
                    # (systemd-run --user o processo distaccato): il
                    # riavvio di dashboard-home non puo' ucciderlo.
                    # Fasi ed esito: GET /api/update/status.
                    return self.send_json(dashboard.start_update())
                if path == "/api/check/google":
                    status = google_status(dashboard.config)
                    if status["connected"]:
                        return self.send_json({"ok": True, "message":
                            "Google collegato: credenziali e token presenti sul dispositivo."})
                    return self.send_json({"ok": False, "message": status["message"]})

                if path in ("/api/backup/save", "/api/backup/restore"):
                    return self.send_json(dashboard.backup(path.endswith("restore")))
                # Backup completo: solo POST, server solo su 127.0.0.1.
                # Il file puo' contenere chiavi: mai in GET, mai nei log.
                if path == "/api/backup/full/download":
                    from urllib.parse import quote
                    filename, body, home_file = \
                        dashboard.full_backup_download()
                    self.send_response(200)
                    self.send_header(
                        "Content-Type", "application/json; charset=utf-8")
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="{filename}"')
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    # Percorso della copia sul Pi, da dichiarare a
                    # schermo: il kiosk puo' non mostrare il download.
                    self.send_header("X-Backup-Home-Copy",
                                     quote(str(home_file)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if path == "/api/backup/full/restore":
                    return self.send_json(
                        dashboard.restore_full(self.read_backup_upload()))
                if path == "/api/backup/full/restore-home":
                    return self.send_json(dashboard.restore_full_from_home())
                if path == "/api/settings":
                    updates = self.read_json()
                    settings = apply_settings(dashboard.config, updates)
                    save_local_config(dashboard.config, dashboard.config_path)
                    if "display.brightness_percent" in updates:
                        dashboard.display.set_brightness(
                            int(dashboard.config["display"]["brightness_percent"]))
                    return self.send_json({"settings": settings})
                if path == "/api/kiosk/exit":
                    # Solo locale (backend su 127.0.0.1): chiude Chromium kiosk
                    # per tornare al desktop senza tastiera, dal touch.
                    def close_browser():
                        for name in ("chromium", "chromium-browser", "chrome"):
                            subprocess.run(["pkill", "-x", name], check=False)
                    threading.Timer(0.5, close_browser).start()
                    return self.send_json({"ok": True})
                if path == "/api/display":
                    payload = self.read_json()
                    action = payload.get("action")
                    sleep_cfg = dashboard.config.get("display_sleep", {})
                    if action == "sleep":
                        return self.send_json(dashboard.display.sleep(
                            int(sleep_cfg.get("brightness_percent", 5))))
                    if action == "set":
                        return self.send_json(dashboard.display.set_brightness(
                            int(payload.get("percent", 100))))
                    if action == "wake":
                        return self.send_json(dashboard.display.wake(
                            int(dashboard.config.get("display", {})
                                .get("brightness_percent", 100))))
                    return self.send_json({"error": "Azione non valida"}, 400)
                if path == "/api/tasks":
                    task = dashboard.tasks.add(self.read_json().get("title", ""))
                    return self.send_json({"task": task}, 201)
                if path == "/api/tasks/clear-completed":
                    removed = dashboard.tasks.clear_completed()
                    return self.send_json({"removed": removed})
                match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)/toggle", path)
                if match:
                    current = next(t for t in dashboard.tasks.list() if t["id"] == match.group(1))
                    task = dashboard.tasks.update(match.group(1), done=not current["done"])
                    return self.send_json({"task": task})
            except StopIteration:
                return self.send_json({"error": "Attività non trovata"}, 404)
            except (ValueError, json.JSONDecodeError) as exc:
                return self.send_json({"error": str(exc)}, 400)
            return self.send_json({"error": "Non trovato"}, 404)

        def do_PATCH(self):
            match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)", urlparse(self.path).path)
            if not match:
                return self.send_json({"error": "Non trovato"}, 404)
            try:
                payload = self.read_json()
                task = dashboard.tasks.update(
                    match.group(1), done=payload.get("done"), title=payload.get("title"))
                return self.send_json({"task": task})
            except KeyError:
                return self.send_json({"error": "Attività non trovata"}, 404)
            except (ValueError, json.JSONDecodeError) as exc:
                return self.send_json({"error": str(exc)}, 400)

        def do_DELETE(self):
            match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)", urlparse(self.path).path)
            if not match:
                return self.send_json({"error": "Non trovato"}, 404)
            try:
                dashboard.tasks.delete(match.group(1))
                return self.send_json({"ok": True})
            except KeyError:
                return self.send_json({"error": "Attività non trovata"}, 404)

    return Handler


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dashboard Home — backend locale")
    parser.add_argument("--config", help="Percorso di config.json")
    parser.add_argument("--host", help="Indirizzo di ascolto (default dalla config)")
    parser.add_argument("--port", type=int, help="Porta (default dalla config)")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    server_cfg = config.get("server") or {}
    host = args.host or server_cfg.get("host") or "127.0.0.1"
    try:
        port = args.port or int(server_cfg.get("port", 8767))
    except (TypeError, ValueError):
        port = 8767
    dashboard = Dashboard(
        config,
        config_path=Path(args.config).expanduser() if args.config else None)
    server = ThreadingHTTPServer((host, port), make_handler(dashboard))
    print(f"Dashboard Home in ascolto su http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nChiusura.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
