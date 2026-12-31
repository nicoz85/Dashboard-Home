import copy
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.calendar_data import demo_events, group_events_by_day
from app.config import (DEFAULT_CONFIG, apply_settings, deep_merge,
                        load_config, public_config)
from app.google_integration import google_status, normalize_google_event, normalize_google_task
from app.display import DisplayControl
from app.holidays import easter_sunday, italian_holidays
from app.home_data import HomeDataService, WEBCAMS
from app.server import Dashboard, make_handler
from app.tasks import TaskStore
from app.weather import parse_open_meteo, weather_label

OPEN_METEO_FIXTURE = {
    "current": {
        "time": "2026-12-24T19:30",
        "temperature_2m": 8.4,
        "apparent_temperature": 6.1,
        "relative_humidity_2m": 72,
        "weather_code": 61,
        "wind_speed_10m": 9.0,
    },
    "daily": {
        "temperature_2m_min": [3.2],
        "temperature_2m_max": [10.5],
        "sunrise": ["2026-12-24T08:03"],
        "sunset": ["2026-12-24T16:43"],
    },
}


class ConfigTests(unittest.TestCase):
    def test_deep_merge_keeps_defaults(self):
        merged = deep_merge(DEFAULT_CONFIG, {"location_name": "Lecco",
                                             "display": {"auto_home_seconds": 60}})
        self.assertEqual(merged["location_name"], "Lecco")
        self.assertEqual(merged["display"]["auto_home_seconds"], 60)
        self.assertTrue(merged["display"]["night_mode"]["enabled"])

    def test_theme_setting_choices(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.assertEqual(config["display"]["theme"], "auto")
        values = apply_settings(config, {"display.theme": "nero"})
        self.assertEqual(values["display.theme"], "nero")
        values = apply_settings(config, {"display.theme": "eink"})
        self.assertEqual(values["display.theme"], "eink")
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.theme": "rosso"})

    def test_general_brightness_setting_and_wake_level(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        values = apply_settings(config, {"display.brightness_percent": 40})
        self.assertEqual(values["display.brightness_percent"], 40)
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.brightness_percent": 5})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "backlight" / "panel"
            device.mkdir(parents=True)
            (device / "max_brightness").write_text("200")
            (device / "brightness").write_text("200")
            (device / "bl_power").write_text("0")
            control = DisplayControl(root / "data", root / "backlight")
            control.set_brightness(40)
            self.assertEqual((device / "brightness").read_text(), "80")
            control.sleep(5)
            self.assertEqual((device / "brightness").read_text(), "10")
            control.wake(40)
            self.assertEqual((device / "brightness").read_text(), "80")


    def test_auto_slide_settings(self):
        config = copy.deepcopy(DEFAULT_CONFIG)
        self.assertFalse(config["display"]["auto_slide_enabled"])
        self.assertEqual(config["display"]["auto_slide_seconds"], 15)
        values = apply_settings(config, {
            "display.auto_slide_enabled": True,
            "display.auto_slide_seconds": 30})
        self.assertTrue(values["display.auto_slide_enabled"])
        self.assertEqual(values["display.auto_slide_seconds"], 30)
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.auto_slide_seconds": 2})
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.auto_slide_seconds": 300})

    def test_webcam_carousel_and_config_scroll_space(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "static" / "app.js").read_text(encoding="utf-8")
        css = (root / "static" / "style.css").read_text(encoding="utf-8")
        # Carrellata webcam: avanza da sola, pausa al tocco sulla foto,
        # permanenza pagina = N webcam x tempo di transizione.
        self.assertIn("scheduleWebcamCarousel", js)
        self.assertIn("webcamPaused = true", js)
        self.assertIn("base * Math.max(1, webcamCount)", js)
        self.assertIn("webcam-bar", js)
        # Tasti ▲▼ Config: spazio riservato a destra, nessuna regola
        # successiva deve annullarlo (causa della sovrapposizione).
        self.assertIn("#config-list { padding-right: 72px; }", css)
        self.assertNotIn("#config-list, #next-days, #task-list { padding-right: 6px; }", css)

    def test_public_config_hides_credential_paths(self):
        public = public_config(load_config("/nonexistent/config.json"))
        self.assertNotIn("credentials_path", json.dumps(public))
        self.assertEqual(public["timezone"], "Europe/Rome")

    def test_old_partial_config_still_starts_on_8767(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "server": {"port": "8767"},
                "timezone": "Fuso/Inesistente",
                "display": "vecchio-formato",
                "modules": {"cielo": 1},
            }))
            cfg = load_config(path)
            self.assertEqual(cfg["server"],
                             {"host": "127.0.0.1", "port": 8767})
            self.assertEqual(cfg["timezone"], "Europe/Rome")
            self.assertIsInstance(cfg["display"], dict)
            self.assertTrue(cfg["modules"]["cielo"])
            self.assertTrue(cfg["modules"]["stelle"])
            public = public_config(cfg)
            self.assertEqual(public["location_name"], "Como")


class WeatherTests(unittest.TestCase):
    def test_parse_open_meteo_fixture(self):
        weather = parse_open_meteo(OPEN_METEO_FIXTURE)
        self.assertTrue(weather["available"])
        self.assertEqual(weather["label"], "Pioggia leggera")
        self.assertEqual(weather["today_max"], 10.5)
        self.assertEqual(weather["sunset"], "16:43")

    def test_unknown_code(self):
        self.assertEqual(weather_label(12345), "Meteo variabile")
        self.assertEqual(weather_label(None), "Meteo non disponibile")


class TaskTests(unittest.TestCase):
    def test_crud_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            store = TaskStore(path)
            task = store.add("  Comprare   il pane ")
            self.assertEqual(task["title"], "Comprare il pane")
            store.update(task["id"], done=True)
            # Rilettura da disco: la persistenza deve sopravvivere al riavvio.
            reopened = TaskStore(path)
            self.assertTrue(reopened.list()[0]["done"])
            self.assertEqual(reopened.clear_completed(), 1)
            self.assertEqual(reopened.list(), [])

    def test_empty_title_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / "tasks.json")
            with self.assertRaises(ValueError):
                store.add("   ")


class CalendarTests(unittest.TestCase):
    def test_demo_events_grouped_by_day(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("Europe/Rome"))
        groups = group_events_by_day(demo_events("Europe/Rome", now=now))
        self.assertEqual(groups[0]["date"], "2026-12-24")
        self.assertGreaterEqual(len(groups[0]["events"]), 3)
        self.assertTrue(any(e["all_day"] for g in groups for e in g["events"]))

    def test_google_normalization(self):
        timed = normalize_google_event(
            {"id": "1", "summary": "Riunione",
             "start": {"dateTime": "2027-01-10T10:00:00+01:00"},
             "end": {"dateTime": "2027-01-10T11:00:00+01:00"}}, "Lavoro")
        self.assertFalse(timed["all_day"])
        self.assertEqual(timed["calendar"], "Lavoro")
        self.assertEqual(timed["calendar_id"], "Lavoro")
        with_id = normalize_google_event(
            {"id": "3", "summary": "X",
             "start": {"dateTime": "2027-01-10T10:00:00+01:00"},
             "end": {"dateTime": "2027-01-10T11:00:00+01:00"}},
            "Lavoro", "lavoro@example.com")
        self.assertEqual(with_id["calendar_id"], "lavoro@example.com")
        all_day = normalize_google_event(
            {"id": "2", "summary": "Festa", "start": {"date": "2027-01-11"},
             "end": {"date": "2027-01-12"}})
        self.assertTrue(all_day["all_day"])
        task = normalize_google_task({"id": "t", "title": "X", "status": "completed"})
        self.assertTrue(task["done"])

    def test_italian_holidays(self):
        from datetime import date
        self.assertEqual(easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(easter_sunday(2027), date(2027, 3, 28))
        holidays = italian_holidays(date(2026, 12, 24), date(2027, 1, 31))
        titles = {h["title"]: h["start"] for h in holidays}
        self.assertEqual(titles["Natale"], "2026-12-25")
        self.assertEqual(titles["Santo Stefano"], "2026-12-26")
        self.assertEqual(titles["Capodanno"], "2027-01-01")
        self.assertEqual(titles["Epifania"], "2027-01-06")
        self.assertTrue(all(h["all_day"] and
                            h["calendar_id"] == "festivita-italiane"
                            for h in holidays))
        full_year = italian_holidays(date(2027, 1, 1), date(2027, 12, 31))
        self.assertEqual(len(full_year), 12)  # 10 fisse + Pasqua + Pasquetta
        local = [{"month": 8, "day": 31,
                  "name": "Sant'Abbondio (patrono di Como)"},
                 {"month": 13, "day": 40, "name": "Voce non valida"}]
        with_local = italian_holidays(date(2027, 8, 1), date(2027, 9, 30),
                                      local)
        self.assertEqual([(h["start"], h["title"]) for h in with_local],
                         [("2027-08-15", "Ferragosto"),
                          ("2027-08-31", "Sant'Abbondio (patrono di Como)")])
        # Il default di configurazione include i patroni di Como e Milano.
        defaults = {(h["month"], h["day"])
                    for h in DEFAULT_CONFIG["display"]["local_holidays"]}
        self.assertEqual(defaults, {(8, 31), (12, 7)})

    def test_google_not_connected_by_default(self):
        status = google_status(DEFAULT_CONFIG)
        self.assertFalse(status["connected"])


class HomeTests(unittest.TestCase):
    def test_home_defaults_no_office(self):
        self.assertNotIn("leave_reminder", DEFAULT_CONFIG)
        self.assertEqual(DEFAULT_CONFIG["display"]["night_mode"]["start"], "22:30")
        self.assertEqual(DEFAULT_CONFIG["display_sleep"]["start"], "23:30")
        self.assertTrue(all(v for k, v in DEFAULT_CONFIG["modules"].items() if k != "attivita"))
        self.assertFalse(DEFAULT_CONFIG["modules"]["attivita"])
        selected = [k for k, v in DEFAULT_CONFIG["webcams"].items() if v]
        self.assertEqual(selected, ["como", "sala-comacina", "tremezzo"])
        self.assertEqual(len(WEBCAMS), 8)

    def test_module_and_webcam_toggles(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        values = apply_settings(config, {"modules.webcam": False,
                                         "webcams.lenno": True})
        self.assertFalse(values["modules.webcam"])
        self.assertTrue(values["webcams.lenno"])
        with self.assertRaises(ValueError):
            apply_settings(config, {"modules.rete": True})
        with self.assertRaises(ValueError):
            apply_settings(config, {"webcams.como": "si"})

    def test_no_network_or_traffic_code(self):
        root = Path(__file__).resolve().parent.parent
        for rel in ("app/server.py", "app/config.py", "app/home_data.py",
                    "static/app.js", "static/index.html"):
            text = (root / rel).read_text(encoding="utf-8").lower()
            for banned in ("traffico", "pihole", "pi-hole", "ip neigh", "ping -c",
                           "leave_reminder", "ora di uscire"):
                self.assertNotIn(banned, text, f"{banned} in {rel}")

    def test_air_and_lake_parsing(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        payloads = [
            {"current": {"european_aqi": 35, "pm2_5": 12.0, "pm10": 18.0,
                         "uv_index": 2.5, "grass_pollen": 4.0}},
            [{"stato": "VA", "valore": "40", "data": "2026-12-26T10:00:00"}] +
            [{"stato": "VA", "valore": "39", "data": "2026-12-25T10:00:00"}] * 150,
        ]
        class Resp:
            def __init__(self, data): self.data = data
            def read(self): return json.dumps(self.data).encode()
            def __enter__(self): return self
            def __exit__(self, *a): return False
        service = HomeDataService(config, opener=lambda req, timeout=15: Resp(payloads.pop(0)))
        air = service.air()
        self.assertEqual(air["aqi_label"], "Discreta")
        self.assertEqual(air["pollen"]["Graminacee"], 4.0)
        lake = service.lake()
        self.assertEqual(lake["level_cm"], 40.0)
        self.assertEqual(lake["trend_24h_cm"], 1.0)
        cams = service.webcams()
        self.assertEqual([c["slug"] for c in cams],
                         ["como", "sala-comacina", "tremezzo"])

    def test_display_sleep_and_wake_with_fake_backlight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backlight"
            device = root / "rpi_backlight"
            device.mkdir(parents=True)
            (device / "brightness").write_text("200")
            (device / "max_brightness").write_text("255")
            (device / "bl_power").write_text("0")
            control = DisplayControl(Path(tmp) / "data", backlight_root=root)
            result = control.sleep(brightness_percent=5)
            self.assertTrue(result["hardware"])
            self.assertEqual((device / "brightness").read_text(), "13")
            result = control.wake()
            self.assertTrue(result["hardware"])
            self.assertEqual((device / "brightness").read_text(), "200")
            self.assertEqual((device / "bl_power").read_text(), "0")
            missing = DisplayControl(Path(tmp) / "data",
                                     backlight_root=Path(tmp) / "vuoto")
            self.assertFalse(missing.sleep()["hardware"])


class HttpSmokeTests(unittest.TestCase):
    def test_endpoints_and_task_flow(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(config, data_dir=Path(tmp))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(dashboard))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urllib.request.urlopen(base + "/api/health") as resp:
                    self.assertTrue(json.load(resp)["ok"])
                with urllib.request.urlopen(base + "/") as resp:
                    self.assertIn("Calendario", resp.read().decode())
                request = urllib.request.Request(
                    base + "/api/tasks", method="POST",
                    data=json.dumps({"title": "Prova"}).encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    task = json.load(resp)["task"]
                request = urllib.request.Request(
                    f"{base}/api/tasks/{task['id']}/toggle", method="POST", data=b"{}",
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    self.assertTrue(json.load(resp)["task"]["done"])
                with urllib.request.urlopen(base + "/api/settings") as resp:
                    settings = json.load(resp)["settings"]
                    self.assertIn("modules.webcam", settings)
                    self.assertIn("webcams.como", settings)
                request = urllib.request.Request(
                    base + "/api/display", method="POST",
                    data=json.dumps({"action": "sleep"}).encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    self.assertIn("hardware", json.load(resp))
                with urllib.request.urlopen(base + "/api/calendar") as resp:
                    payload = json.load(resp)
                    self.assertEqual(payload["source"], "none")
                    # Il filtro "Tutti / solo questo calendario" ha bisogno
                    # dell'elenco calendari e dell'ID su ogni evento.
                    self.assertGreaterEqual(len(payload["calendars"]), 1)
                    self.assertTrue(all(e.get("calendar_id")
                                        for e in payload["events"]))
                    self.assertIn("festivita-italiane",
                                  {c["id"] for c in payload["calendars"]})
            finally:
                server.shutdown()


if __name__ == "__main__":
    unittest.main()


class ConnectivityTest(unittest.TestCase):
    def test_online_offline_and_cache(self):
        from app.connectivity import ConnectivityService
        calls = []
        svc = ConnectivityService(probe=lambda: calls.append(1) or True)
        self.assertEqual(svc.online(), {"online": True})
        self.assertEqual(svc.online(), {"online": True})
        self.assertEqual(len(calls), 1)
        svc2 = ConnectivityService(probe=lambda: (_ for _ in ()).throw(OSError()))
        self.assertEqual(svc2.online(), {"online": False})

    def test_online_offline_text_and_dot_top_right(self):
        root = Path(__file__).resolve().parent.parent
        html = (root / "static/index.html").read_text()
        css = (root / "static/style.css").read_text()
        js = (root / "static/app.js").read_text()
        # Scritta visibile piu' pallino, in alto a destra nella home
        # (meta-right), come la dashboard lavoro: non solo puntino
        # in fondo alla barra pagine.
        self.assertIn('class="meta-right"><span id="net-status"', html)
        self.assertIn('id="net-label">Connessione…</span>', html)
        self.assertIn('class="net-dot"', html)
        self.assertEqual(html.count('id="net-status"'), 1)
        self.assertLess(html.index('id="net-status"'),
                        html.index('data-view="lago_aria"'))
        self.assertIn("#net-status.online .net-dot { background: #3f9e4d; }", css)
        self.assertIn("#net-status.offline .net-dot { background: #c0392b; }", css)
        self.assertNotIn("bottom: calc((var(--nav-h) - 12px) / 2)", css)
        self.assertNotIn("#nav { padding-right: 38px; }", css)
        # Controllo vero, attesa limitata, testo aggiornato.
        self.assertIn('fetch("/api/online"', js)
        self.assertIn('label.textContent = online ? "Online" : "Offline"', js)
        self.assertIn("ctrl.abort(), 9000", js)
        self.assertIn("setInterval(refreshNetStatus, 30000)", js)
        self.assertIn('"Connessione internet attiva"', js)

    def test_connectivity_fallback_probe(self):
        from app import connectivity
        calls = []
        def fake_one(url, timeout):
            calls.append(url)
            if "open-meteo" in url:
                raise OSError("giù")
            return True
        original = connectivity._probe_one
        connectivity._probe_one = fake_one
        try:
            self.assertTrue(connectivity._probe())
        finally:
            connectivity._probe_one = original
        self.assertEqual(len(calls), 2)


class BackupAndPictureTests(unittest.TestCase):
    def test_backup_excludes_secrets_and_coordinates(self):
        from app.config import sanitized_backup
        cfg = {"display": {"theme": "nero"},
               "leave_reminder": {"chiave_api": "SEGRETO",
                                  "to": {"name": "Casa", "latitude": 1, "longitude": 2}},
               "google": {"token_path": "/x"}}
        text = str(sanitized_backup(cfg))
        self.assertNotIn("SEGRETO", text)
        self.assertNotIn("latitude", text)

    def test_picture_mode_default_off_and_editable(self):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        self.assertFalse(cfg["display"]["picture_mode"]["enabled"])
        apply_settings(cfg, {"display.picture_mode.enabled": True,
                             "display.picture_mode.start": "20:30"})
        self.assertTrue(cfg["display"]["picture_mode"]["enabled"])
        self.assertEqual(cfg["display"]["picture_mode"]["start"], "20:30")


class FullBackupTests(unittest.TestCase):
    FAKE_SECRET = "CHIAVE-FINTA-SOLO-PER-TEST"

    def _config_with_secret(self, home):
        config = copy.deepcopy(DEFAULT_CONFIG)
        config["latitude"] = 45.123456
        config["longitude"] = 9.654321
        config["servizio_finto"] = {"chiave_api": self.FAKE_SECRET}
        config["modules"]["attivita"] = True
        config["_migrations"] = {"attivita_off_2026": True}
        config["google"]["credentials_path"] = str(
            home / ".config/dashboard-home/google-client-secret.json")
        config["google"]["token_path"] = str(
            home / ".config/dashboard-home/google-token.json")
        return config

    def test_full_backup_sections_and_secret_only_there(self):
        from app.config import editable_settings
        from app.full_backup import backup_filename, build_full_backup
        with tempfile.TemporaryDirectory() as tmp:
            home, data = Path(tmp) / "home", Path(tmp) / "data"
            data.mkdir(parents=True)
            (data / "display.json").write_text('{"brightness": 180}')
            (data / "update-check.json").write_text('{"cache": true}')
            config = self._config_with_secret(home)
            # Nessun file Google sul Pi: sezione presente ma vuota.
            payload = build_full_backup(
                config, tasks=[{"id": "1", "title": "Prova", "done": False}],
                data_dir=data, version="abc1234 · 2026-12-27",
                when=datetime(2026, 12, 27, 10, 0,
                              tzinfo=ZoneInfo("Europe/Rome")))
            self.assertEqual(payload["tipo"],
                             "backup-completo-dashboard-home")
            self.assertEqual(payload["progetto"], "Dashboard-Home")
            self.assertEqual(payload["versione_dashboard"],
                             "abc1234 · 2026-12-27")
            self.assertIn("istruzioni_ripristino", payload)
            self.assertIn("MAI su GitHub", payload["avviso"])
            full = payload["configurazione_completa"]
            self.assertEqual(full["servizio_finto"]["chiave_api"],
                             self.FAKE_SECRET)
            self.assertEqual(full["latitude"], 45.123456)
            self.assertTrue(full["modules"]["attivita"])
            self.assertEqual(payload["attivita_locali"][0]["title"], "Prova")
            self.assertTrue(payload["stato_locale"]
                            ["marcatori_migrazione"]["attivita_off_2026"])
            self.assertEqual(payload["stato_locale"]["display"],
                             {"brightness": 180})
            self.assertFalse(payload["credenziali_google"]["presenti"])
            self.assertNotIn("update-check",
                             json.dumps(payload["stato_locale"]))
            self.assertEqual(
                backup_filename(datetime(2026, 12, 27)),
                "backup-completo-dashboard-home-2026-12-27.json")
            # Il segreto finto sta solo nel backup completo: mai nelle
            # API pubbliche (config pubblica e impostazioni pannello).
            self.assertNotIn(self.FAKE_SECRET,
                             json.dumps(public_config(config)))
            self.assertNotIn(self.FAKE_SECRET,
                             json.dumps(editable_settings(config)))

    def test_full_backup_includes_existing_google_files_only(self):
        from app.full_backup import build_full_backup
        with tempfile.TemporaryDirectory() as tmp:
            home, data = Path(tmp) / "home", Path(tmp) / "data"
            data.mkdir(parents=True)
            config = self._config_with_secret(home)
            token = Path(config["google"]["token_path"])
            token.parent.mkdir(parents=True)
            token.write_text(json.dumps({"token": "TOKEN-FINTO-TEST"}))
            payload = build_full_backup(config, tasks=[], data_dir=data)
            google = payload["credenziali_google"]
            self.assertTrue(google["presenti"])
            self.assertIn("token", google["file"])
            self.assertNotIn("credenziali", google["file"])
            self.assertEqual(
                google["file"]["token"]["contenuto_json"]["token"],
                "TOKEN-FINTO-TEST")

    def test_restore_validation_rejects_wrong_files(self):
        from app.config import sanitized_backup
        from app.full_backup import validate_full_backup
        for bad in (None, [], {}, {"tipo": "altro", "progetto": "Dashboard-Home"},
                    {"tipo": "backup-completo-dashboard-home",
                     "progetto": "Altro-Progetto",
                     "configurazione_completa": {"a": 1}},
                    sanitized_backup(copy.deepcopy(DEFAULT_CONFIG))):
            with self.assertRaises(ValueError):
                validate_full_backup(bad)

    def test_restore_writes_config_tasks_google_and_safety_copy(self):
        import stat as stat_module
        from app.full_backup import build_full_backup, restore_full_backup
        with tempfile.TemporaryDirectory() as tmp:
            home, data = Path(tmp) / "home", Path(tmp) / "data"
            data.mkdir(parents=True)
            config = self._config_with_secret(home)
            config["server"] = {"host": "0.0.0.0", "port": 9999}
            token = Path(config["google"]["token_path"])
            token.parent.mkdir(parents=True)
            token.write_text(json.dumps({"token": "TOKEN-FINTO-TEST"}))
            payload = build_full_backup(
                config, tasks=[{"id": "t1", "title": "Da ripristinare",
                                "done": True, "source": "local"}],
                data_dir=data)
            # Nuova micro SD: home e data vuote, config corrente default.
            home2, data2 = Path(tmp) / "home2", Path(tmp) / "data2"
            home2.mkdir(); data2.mkdir()
            config_path = Path(tmp) / "config.json"
            current = copy.deepcopy(DEFAULT_CONFIG)
            result = restore_full_backup(
                payload, current_config=current, data_dir=data2,
                config_path=config_path, home_dir=home2)
            self.assertTrue(result["ok"])
            restored = json.loads(config_path.read_text())
            self.assertEqual(restored["servizio_finto"]["chiave_api"],
                             self.FAKE_SECRET)
            # Porta/host restano quelli correnti, mai quelli del file.
            self.assertEqual(restored["server"],
                             {"host": "127.0.0.1", "port": 8767})
            self.assertEqual(
                stat_module.S_IMODE(config_path.stat().st_mode), 0o600)
            tasks = json.loads((data2 / "tasks.json").read_text())
            self.assertEqual(tasks[0]["title"], "Da ripristinare")
            self.assertTrue(Path(result["safety_copy"]).exists())
            # Il token torna nella posizione configurata, permessi 600.
            # (Percorso assoluto della vecchia home: fuori da home2,
            # quindi viene saltato e dichiarato, mai scritto fuori.)
            self.assertEqual(result["google_skipped"], ["token"])

    def test_restore_google_inside_home(self):
        import stat as stat_module
        from app.full_backup import build_full_backup, restore_full_backup
        with tempfile.TemporaryDirectory() as tmp:
            home, data = Path(tmp) / "home", Path(tmp) / "data"
            data.mkdir(parents=True)
            config = self._config_with_secret(home)
            config["google"]["token_path"] = (
                ".config/dashboard-home/google-token.json")
            token = home / ".config/dashboard-home/google-token.json"
            token.parent.mkdir(parents=True)
            token.write_text(json.dumps({"token": "TOKEN-FINTO-TEST"}))
            payload = build_full_backup(config, tasks=[], data_dir=data,
                                        home_dir=home)
            token.unlink()
            result = restore_full_backup(
                payload, current_config=copy.deepcopy(DEFAULT_CONFIG),
                data_dir=data, config_path=Path(tmp) / "config.json",
                home_dir=home)
            self.assertEqual(result["google_restored"], ["token"])
            self.assertEqual(json.loads(token.read_text())["token"],
                             "TOKEN-FINTO-TEST")
            self.assertEqual(
                stat_module.S_IMODE(token.stat().st_mode), 0o600)

    def test_http_download_headers_and_upload_restore(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as tmp:
            home, data = Path(tmp) / "home", Path(tmp) / "data"
            home.mkdir(); data.mkdir()
            config = self._config_with_secret(home)
            dashboard = Dashboard(config, data_dir=data,
                                  config_path=Path(tmp) / "config.json",
                                  home_dir=home)
            dashboard.tasks.add("Attivita di prova")
            server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         make_handler(dashboard))
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                # Solo POST: in GET il backup completo non esiste.
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(
                        base + "/api/backup/full/download")
                self.assertEqual(ctx.exception.code, 404)
                request = urllib.request.Request(
                    base + "/api/backup/full/download", method="POST",
                    data=b"")
                with urllib.request.urlopen(request) as resp:
                    disposition = resp.headers["Content-Disposition"]
                    self.assertIn("attachment", disposition)
                    self.assertRegex(
                        disposition,
                        r'filename="backup-completo-dashboard-home-'
                        r'\d{4}-\d{2}-\d{2}\.json"')
                    home_copy = resp.headers["X-Backup-Home-Copy"]
                    body = resp.read().decode()
                payload = json.loads(body)
                self.assertIn(self.FAKE_SECRET, body)
                self.assertEqual(payload["attivita_locali"][0]["title"],
                                 "Attivita di prova")
                # Copia identica nella home, percorso dichiarato.
                from urllib.parse import unquote
                self.assertTrue(Path(unquote(home_copy)).exists())
                # Il segreto non esce dalle API pubbliche.
                with urllib.request.urlopen(base + "/api/settings") as resp:
                    self.assertNotIn(self.FAKE_SECRET,
                                     resp.read().decode())
                # Upload di un file sbagliato: 400, niente cambia.
                request = urllib.request.Request(
                    base + "/api/backup/full/restore", method="POST",
                    data=json.dumps({"tipo": "altro"}).encode(),
                    headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(request)
                self.assertEqual(ctx.exception.code, 400)
                # Upload del backup vero: ripristino ok, risposta senza
                # segreti.
                request = urllib.request.Request(
                    base + "/api/backup/full/restore", method="POST",
                    data=body.encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    result = json.load(resp)
                self.assertTrue(result["ok"])
                self.assertNotIn(self.FAKE_SECRET, json.dumps(result))
                # Ripristino dalla copia nella home (nuova micro SD).
                request = urllib.request.Request(
                    base + "/api/backup/full/restore-home", method="POST",
                    data=b"")
                with urllib.request.urlopen(request) as resp:
                    self.assertTrue(json.load(resp)["ok"])
            finally:
                server.shutdown()


class SkyTests(unittest.TestCase):
    def test_moon_known_full_moon(self):
        from datetime import datetime, timezone
        from app.sky import moon
        # Luna piena nota: 25 gennaio 2024.
        m = moon(datetime(2024, 1, 25, 18, 0, tzinfo=timezone.utc))
        self.assertGreater(m["illumination_percent"], 95)
        self.assertEqual(m["phase"], "Luna piena")

    def test_next_shower(self):
        from datetime import date
        from app.sky import next_shower
        sh = next_shower(date(2026, 12, 26))
        self.assertEqual(sh["name"], "Quadrantidi")
        self.assertEqual(sh["days"], 8)

    def test_planets_smoke_and_tle_parser(self):
        from datetime import datetime, timezone
        from app.sky import parse_tle, planets
        result = planets(datetime(2026, 12, 26, 21, 0,
                                  tzinfo=timezone.utc))
        self.assertIsInstance(result, list)
        for p in result:
            self.assertIn(p["direction"],
                          ["nord", "nord-est", "est", "sud-est", "sud",
                           "sud-ovest", "ovest", "nord-ovest"])
        tle = parse_tle(
            "ISS (ZARYA)\n"
            "1 25544U 98067A   26360.50000000  .00016717  00000-0  "
            "10270-3 0  9000\n"
            "2 25544  51.6400 208.9163 0006703  69.9862  25.2906 "
            "15.49560532    10\n")
        self.assertAlmostEqual(tle["inclination"], 51.64)
        self.assertAlmostEqual(tle["mean_motion"], 15.49560532)

    def test_attivita_off_by_default_and_migration(self):
        import json as _json
        import tempfile
        from pathlib import Path as _P
        from app.config import load_config
        self.assertFalse(DEFAULT_CONFIG["modules"]["attivita"])
        self.assertTrue(DEFAULT_CONFIG["modules"]["cielo"])
        with tempfile.TemporaryDirectory() as tmp:
            path = _P(tmp) / "config.json"
            path.write_text(_json.dumps(
                {"modules": {"attivita": True}}), encoding="utf-8")
            cfg = load_config(path)
            self.assertFalse(cfg["modules"]["attivita"])
            # Riattivata da Config e salvata col marcatore: resta attiva.
            cfg["modules"]["attivita"] = True
            path.write_text(_json.dumps(cfg), encoding="utf-8")
            self.assertTrue(load_config(path)["modules"]["attivita"])

class MeteoPageTests(unittest.TestCase):
    def test_humidity_parsed_and_meteo_labels(self):
        from app.weather import parse_open_meteo
        payload = {"current": {"temperature_2m": 8.4, "relative_humidity_2m": 72,
                               "weather_code": 2, "time": "2026-12-27T10:00"},
                   "daily": {"time": ["2026-12-27"], "temperature_2m_min": [3],
                             "temperature_2m_max": [10], "weather_code": [2],
                             "precipitation_probability_max": [20],
                             "sunrise": ["2026-12-27T08:00"], "sunset": ["2026-12-27T16:45"]},
                   "hourly": {"time": [], "temperature_2m": [], "weather_code": []}}
        w = parse_open_meteo(payload)
        self.assertEqual(w["humidity"], 72)
        root = Path(__file__).resolve().parent.parent
        index = (root / "static/index.html").read_text(encoding="utf-8")
        app = (root / "static/app.js").read_text(encoding="utf-8")
        self.assertIn("<h1>Meteo</h1>", index)
        self.assertIn('fine_settimana:"Meteo"', app)
        self.assertIn("umidità", app)
        # Pagina Meteo rifatta: data sempre in ogni riga, mai solo
        # "Domani"/giorno della settimana, pioggia come sola percentuale.
        self.assertIn("fmtDate", app)
        self.assertNotIn('"Domani"', app.split("function renderWeekend")[1].split("function calendarList")[0])
        self.assertIn("meteo-head", app)


class UpdateMaintenanceTests(unittest.TestCase):
    """Regressione: aggiornamento dal touch mai muto ne' bloccato."""

    def test_status_file_log_tail_and_stale_detection(self):
        from app.update_runner import read_status, write_status
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            idle = read_status(data)
            self.assertEqual(idle["phase"], "idle")
            self.assertFalse(idle["running"])
            self.assertEqual(idle["log_tail"], [])
            write_status(data, "downloading",
                         "Scarico da GitHub (al massimo 60 secondi).",
                         started_at=1000.0, now=1005.0)
            (data / "update.log").write_text(
                "\n".join(f"riga {i}" for i in range(20)) + "\n")
            status = read_status(data, now=1010.0)
            self.assertEqual(status["phase"], "downloading")
            self.assertEqual(status["label"], "Scarico da GitHub")
            self.assertTrue(status["running"])
            self.assertEqual(status["elapsed_seconds"], 10)
            self.assertEqual(len(status["log_tail"]), 12)
            self.assertEqual(status["log_tail"][-1], "riga 19")
            # Silenzio lungo = interrotto dichiarato, con istruzione touch.
            stale = read_status(data, now=1005.0 + 301)
            self.assertEqual(stale["phase"], "error")
            self.assertFalse(stale["running"])
            self.assertIn("Aggiorna Dashboard Home", stale["message"])
            write_status(data, "success", "Aggiornamento riuscito.",
                         ok=True, started_at=2000.0, now=2030.0)
            done = read_status(data, now=2100.0)
            self.assertTrue(done["ok"])
            self.assertEqual(done["elapsed_seconds"], 30)
            (data / "update-status.json").write_text("{rotto")
            broken = read_status(data)
            self.assertEqual(broken["phase"], "error")
            self.assertIn("Verifica repository", broken["message"])

    def test_launch_prefers_systemd_run_and_falls_back_detached(self):
        import subprocess as sp
        from app.update_runner import build_launch, launch_update, read_status
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            mode, command, env = build_launch(
                root, data, 8767,
                which=lambda name: "/usr/bin/systemd-run")
            self.assertEqual(mode, "systemd-run")
            self.assertIn("--user", command)
            self.assertIn("--collect", command)
            self.assertTrue(any(c.startswith("--unit=dashboard-home-update-")
                                for c in command))
            self.assertIn("--setenv=DASHBOARD_PORT=8767", command)
            self.assertEqual(env["DASHBOARD_SERVICE"], "dashboard-home")
            mode, command, _ = build_launch(
                root, data, 8767, which=lambda name: None)
            self.assertEqual(mode, "detached")
            self.assertTrue(command[1].endswith("scripts/update.sh"))
            # systemd-run presente ma guasto: ripiego distaccato, non resa.
            popen_calls = []
            def fake_popen(cmd, **kwargs):
                popen_calls.append((cmd, kwargs))
                return object()
            launched = launch_update(
                root, data, 8767,
                which=lambda name: "/usr/bin/systemd-run",
                run=lambda *a, **k: sp.CompletedProcess(
                    a[0], 1, stdout="", stderr="sessione non raggiungibile"),
                popen=fake_popen)
            self.assertEqual(launched["mode"], "detached")
            self.assertTrue(popen_calls[0][1]["start_new_session"])
            self.assertEqual(read_status(data)["phase"], "starting")
            self.assertIn("systemd-run non riuscito",
                          (data / "update.log").read_text())

    def test_update_status_endpoint(self):
        from app.update_runner import write_status
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_status(data, "error",
                         "Scarico da GitHub non riuscito: riprova.",
                         ok=False)
            (data / "update.log").write_text("prima\nultima riga\n")
            dashboard = Dashboard(config, data_dir=data)
            server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         make_handler(dashboard))
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                with urllib.request.urlopen(base + "/api/update/status") as r:
                    payload = json.load(r)
                self.assertEqual(payload["phase"], "error")
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["log_tail"][-1], "ultima riga")
            finally:
                server.shutdown()

    def test_frontend_and_scripts_show_phases(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "static/app.js").read_text(encoding="utf-8")
        html = (root / "static/index.html").read_text(encoding="utf-8")
        update = (root / "scripts/update.sh").read_text(encoding="utf-8")
        install = (root / "scripts/install.sh").read_text(encoding="utf-8")
        for label in ("Scarico da GitHub", "Riavvio servizio",
                      "Aspetto che torni"):
            self.assertIn(label, js)
            self.assertIn(label, update)
        self.assertIn("/api/update/status", js)
        self.assertIn("UPDATE_TOTAL_SECONDS = 180", js)
        self.assertNotIn("90000", js)  # vecchia attesa muta di 90 secondi
        self.assertIn("button.disabled = false", js)
        self.assertIn("Aggiorna Dashboard Home", js)
        self.assertIn("maintenance-update-log", html)
        self.assertIn("data/update.log", html)
        self.assertIn('timeout --foreground "$GIT_TIMEOUT" git pull', update)
        self.assertIn("GIT_TIMEOUT_SECONDS:-60", update)
        self.assertIn("/api/health", update)
        self.assertIn("update-status.json", update)
        self.assertIn("KillMode=process", install)

    def _make_clone(self, tmp):
        import os
        import shutil
        import subprocess as sp
        root = Path(__file__).resolve().parent.parent
        origin = Path(tmp) / "origin"
        (origin / "scripts").mkdir(parents=True)
        shutil.copy(root / "scripts/update.sh", origin / "scripts/update.sh")
        (origin / "versione.txt").write_text("uno\n")
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1",
               "HOME": tmp}
        def git(cwd, *args):
            sp.run(["git", "-C", str(cwd), *args], check=True, env=env,
                   capture_output=True, text=True)
        sp.run(["git", "init", "-q", "-b", "main", str(origin)],
               check=True, env=env, capture_output=True)
        git(origin, "config", "user.email", "test@example.invalid")
        git(origin, "config", "user.name", "Test")
        git(origin, "add", ".")
        git(origin, "commit", "-qm", "uno")
        clone = Path(tmp) / "clone"
        sp.run(["git", "clone", "-q", str(origin), str(clone)],
               check=True, env=env, capture_output=True)
        git(clone, "config", "user.email", "test@example.invalid")
        git(clone, "config", "user.name", "Test")
        (origin / "versione.txt").write_text("due\n")
        git(origin, "commit", "-qam", "due")
        head = sp.run(["git", "-C", str(origin), "rev-parse", "--short",
                       "HEAD"], check=True, env=env, capture_output=True,
                      text=True).stdout.strip()
        fakebin = Path(tmp) / "bin"
        fakebin.mkdir()
        (fakebin / "systemctl").write_text(
            "#!/bin/sh\necho \"$@\" >> \"$FAKE_CALLS\"\nexit 0\n")
        (fakebin / "curl").write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            "  *api/health*) exit \"${FAKE_HEALTH_RC:-0}\" ;;\n"
            "  *api/settings*) git rev-parse --short HEAD ;;\n"
            "esac\nexit 0\n")
        for name in ("systemctl", "curl"):
            (fakebin / name).chmod(0o755)
        run_env = {**env, "PATH": f"{fakebin}:{os.environ['PATH']}",
                   "FAKE_CALLS": str(Path(tmp) / "calls.txt"),
                   "DASHBOARD_PORT": "8767",
                   "DASHBOARD_UPDATE_HEALTH_TIMEOUT_SECONDS": "5",
                   "DASHBOARD_UPDATE_HEALTH_POLL_SECONDS": "1"}
        return clone, head, run_env

    def test_update_script_success_health_and_failures(self):
        import subprocess as sp
        with tempfile.TemporaryDirectory() as tmp:
            clone, head, env = self._make_clone(tmp)
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual((clone / "versione.txt").read_text(), "due\n")
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertEqual(status["phase"], "success")
            self.assertTrue(status["ok"])
            self.assertEqual(status["version_after"], head)
            log = (clone / "data/update.log").read_text()
            for label in ("Scarico da GitHub", "Riavvio servizio",
                          "Aspetto che torni", "Aggiornamento riuscito"):
                self.assertIn(label, log)
            calls = Path(env["FAKE_CALLS"]).read_text()
            self.assertIn("restart dashboard-home.service", calls)
            # Niente autostart anche dopo update: boot disabilitato,
            # unit e collegamenti ricreati nella HOME di prova.
            self.assertIn("disable dashboard-home.service", calls)
            self.assertTrue((Path(tmp) / ".config/systemd/user"
                             / "dashboard-home.service").exists())
            self.assertTrue((Path(tmp) / "Desktop"
                             / "Dashboard-Home.desktop").exists())
            self.assertTrue((Path(tmp) / "Desktop"
                             / "Aggiorna-Dashboard-Home.desktop").exists())
            # Servizio che non torna: errore chiaro, non attesa muta.
            env2 = {**env, "FAKE_HEALTH_RC": "1",
                    "DASHBOARD_UPDATE_HEALTH_TIMEOUT_SECONDS": "2"}
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env2, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 1)
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertEqual(status["phase"], "error")
            self.assertIn("non e' tornata entro 2 secondi",
                          status["message"])
            self.assertIn("Dashboard Home", status["message"])
            # GitHub muto: il timeout dello scarico diventa un esito.
            fakebin = Path(tmp) / "bin"
            (fakebin / "timeout").write_text(
                "#!/bin/sh\ncase \"$*\" in *git*) exit 124;; esac\n"
                "exec /usr/bin/timeout \"$@\"\n")
            (fakebin / "timeout").chmod(0o755)
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 1)
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertIn("non ha risposto entro 60 secondi",
                          status["message"])



class ShortcutOnlyLifecycleTests(unittest.TestCase):
    """Niente autostart: install/update/kiosk, solo collegamento."""

    def test_scripts_disable_boot_and_remove_autostart(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("install.sh", "update.sh", "kiosk.sh"):
            script = (root / "scripts" / name).read_text(encoding="utf-8")
            self.assertIn("disable", script, name)
            self.assertIn("dashboard-home-kiosk.desktop", script, name)
            self.assertIn(".config/labwc/autostart", script, name)
            self.assertNotIn("systemctl --user enable", script, name)
        install = (root / "scripts/install.sh").read_text(encoding="utf-8")
        self.assertNotIn("Riavvia il Pi per vedere la dashboard", install)
        self.assertIn("tocca il collegamento Dashboard Home", install)
        update = (root / "scripts/update.sh").read_text(encoding="utf-8")
        self.assertIn("ensure_shortcut_only", update)
        kiosk = (root / "scripts/kiosk.sh").read_text(encoding="utf-8")
        # Mai Chromium su pagina morta: prima health, poi browser.
        self.assertLess(kiosk.index("start_backend"),
                        kiosk.index('exec "$BROWSER"'))
        self.assertIn("data/backend.log", kiosk)
        self.assertIn("Aggiorna Dashboard Home", kiosk)

    def test_kiosk_repairs_missing_service_and_cleans_autostart(self):
        import os
        import shutil
        import subprocess as sp
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            project = Path(tmp) / "Dashboard-Home"
            (project / "scripts").mkdir(parents=True)
            (project / "app").mkdir()
            shutil.copy(root / "scripts/kiosk.sh",
                        project / "scripts/kiosk.sh")
            # Backend finto: health risponde solo dopo il "restart"
            # del servizio ricreato (flag scritto dal systemctl finto).
            fakebin = Path(tmp) / "bin"
            fakebin.mkdir()
            (fakebin / "systemctl").write_text(
                "#!/bin/sh\n"
                "echo \"$@\" >> \"$FAKE_CALLS\"\n"
                "case \"$*\" in *restart*) touch \"$FAKE_UP\";; esac\n"
                "exit 0\n")
            (fakebin / "curl").write_text(
                "#!/bin/sh\n[ -f \"$FAKE_UP\" ]\n")
            (fakebin / "chromium-browser").write_text(
                "#!/bin/sh\necho \"$@\" >> \"$FAKE_BROWSER\"\n")
            for name in ("systemctl", "curl", "chromium-browser"):
                (fakebin / name).chmod(0o755)
            autostart = home / ".config/autostart"
            autostart.mkdir(parents=True)
            (autostart / "dashboard-home-kiosk.desktop").write_text("x")
            labwc = home / ".config/labwc"
            labwc.mkdir(parents=True)
            (labwc / "autostart").write_text(
                "bash /home/pi/Dashboard-Home/scripts/kiosk.sh &\n"
                "altra-riga-da-tenere\n")
            env = {**os.environ, "HOME": str(home),
                   "PATH": f"{fakebin}:{os.environ['PATH']}",
                   "FAKE_CALLS": str(Path(tmp) / "calls.txt"),
                   "FAKE_UP": str(Path(tmp) / "up"),
                   "FAKE_BROWSER": str(Path(tmp) / "browser.txt")}
            result = sp.run(["bash", "scripts/kiosk.sh"], cwd=project,
                            env=env, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = Path(env["FAKE_CALLS"]).read_text()
            self.assertIn("disable dashboard-home.service", calls)
            self.assertIn("restart dashboard-home.service", calls)
            self.assertNotIn("enable", calls)
            unit = (home / ".config/systemd/user"
                    / "dashboard-home.service").read_text()
            self.assertIn(str(project), unit)
            self.assertFalse(
                (autostart / "dashboard-home-kiosk.desktop").exists())
            labwc_text = (labwc / "autostart").read_text()
            self.assertNotIn("kiosk.sh", labwc_text)
            self.assertIn("altra-riga-da-tenere", labwc_text)
            self.assertIn("--app=http://127.0.0.1:8767",
                          Path(env["FAKE_BROWSER"]).read_text())

class StellePageTests(unittest.TestCase):
    """Pagina Stelle: mappa circolare sopra Como, sempre scura."""

    def _map(self, dt):
        from app.stars import star_map
        return star_map(dt.replace(tzinfo=ZoneInfo("Europe/Rome")))

    def test_catalog_integrity(self):
        from app.star_catalog import CONSTELLATIONS, STARS
        names = [s[0] for s in STARS]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(STARS), 180)
        for _name, ra_h, dec, _mag, key in STARS:
            self.assertTrue(0 <= ra_h < 24)
            self.assertTrue(-90 <= dec <= 90)
            self.assertIn(key, CONSTELLATIONS)
        for _label, _prom, pairs in CONSTELLATIONS.values():
            for a, b in pairs:
                self.assertIn(a, names)
                self.assertIn(b, names)

    def test_projection_cardinals_east_left_west_right(self):
        from app.stars import CENTER, project
        # Convenzione celeste: est a sinistra, ovest a destra.
        self.assertLess(project(0, 90)[0], CENTER)    # est
        self.assertGreater(project(0, 270)[0], CENTER)  # ovest
        self.assertLess(project(0, 0)[1], CENTER)     # nord in alto
        self.assertGreater(project(0, 180)[1], CENTER)  # sud in basso
        self.assertEqual(project(90, 123), (CENTER, CENTER))  # zenit

    def test_winter_evening_map(self):
        m = self._map(datetime(2026, 12, 27, 21, 30))
        self.assertTrue(m["available"])
        self.assertEqual(m["date_label"], "27/12/2026")
        self.assertEqual(m["time_label"], "21:30")
        self.assertLess(m["sun_altitude_deg"], -12)
        names = {s["name"] for s in m["stars"]}
        self.assertIn("Betelgeuse", names)      # Orione in cielo
        self.assertIn("Stella Polare", names)
        polaris = next(s for s in m["stars"]
                       if s["name"] == "Stella Polare")
        # Da Como la Polare sta a circa 46 gradi, verso nord.
        self.assertTrue(43 <= polaris["altitude_deg"] <= 49)
        self.assertTrue(polaris["azimuth_deg"] >= 350
                        or polaris["azimuth_deg"] <= 10)
        labels = [l["name"] for l in m["labels"]]
        self.assertIn("Orione", labels)
        self.assertLessEqual(len(labels), 13)
        self.assertTrue(m["best"])
        self.assertLessEqual(len(m["best"]), 4)
        for b in m["best"]:
            self.assertIn("where", b)
        # Fonte onesta: selezione manuale, niente HYG dichiarato.
        self.assertIn("selezione manuale", m["source"])
        self.assertNotIn("HYG", m["source"])

    def test_labels_do_not_overlap(self):
        from app.stars import _label_box, _overlaps
        for dt in (datetime(2026, 12, 27, 21, 30),
                   datetime(2026, 7, 15, 22, 30),
                   datetime(2026, 4, 15, 22, 0),
                   datetime(2026, 10, 15, 21, 0)):
            m = self._map(dt)
            boxes = [_label_box(l["x"], l["y"], l["name"])
                     for l in m["labels"]]
            for i, a in enumerate(boxes):
                for b in boxes[i + 1:]:
                    self.assertFalse(_overlaps(a, b),
                                     f"{dt}: etichette sovrapposte")

    def test_daylight_note_and_no_daytime_planets(self):
        m = self._map(datetime(2026, 12, 27, 12, 0))
        self.assertIn("ancora chiaro", m["light_note"])
        self.assertEqual([b for b in m["bodies"]
                          if b["kind"] == "pianeta"], [])

    def test_toggle_default_on_and_editable(self):
        self.assertTrue(DEFAULT_CONFIG["modules"]["stelle"])
        config = copy.deepcopy(DEFAULT_CONFIG)
        values = apply_settings(config, {"modules.stelle": False})
        self.assertFalse(values["modules.stelle"])
        self.assertFalse(config["modules"]["stelle"])
        # Config vecchia senza la chiave: il default la accende.
        merged = deep_merge(DEFAULT_CONFIG, {"modules": {"cielo": True}})
        self.assertTrue(merged["modules"]["stelle"])

    def test_page_wiring_rotation_and_config(self):
        root = Path(__file__).resolve().parent.parent
        index = (root / "static/index.html").read_text(encoding="utf-8")
        app = (root / "static/app.js").read_text(encoding="utf-8")
        css = (root / "static/style.css").read_text(encoding="utf-8")
        # Pagina presente, Cielo resta una scheda separata.
        self.assertIn('data-view="stelle"', index)
        self.assertIn('data-view="cielo"', index)
        self.assertIn("<h1>Stelle</h1>", index)
        self.assertIn("Si vedono meglio adesso", index)
        # Ordine pagine: Stelle dopo Cielo, quindi entra da sola in
        # scorrimento automatico e modalita' quadro (girano su HASHES).
        self.assertIn('"cielo","stelle","calendario"', app)
        self.assertIn('stelle:"Stelle"', app)
        self.assertIn("renderStars(state.stars)", app)
        # Toggle in Config e pagina sempre scura.
        self.assertIn('key: "modules.stelle", label: "Pagina Stelle"', app)
        self.assertIn(".page.stelle-page", css)
        self.assertIn("background: #070b14", css)
        self.assertIn("stars-active", app)
        # Niente link esterni nella pagina Stelle.
        stelle_html = index.split('data-view="stelle"')[1].split("</section>")[0]
        self.assertNotIn("http", stelle_html)
        self.assertNotIn("<a ", stelle_html)

    def test_state_includes_stars(self):
        with tempfile.TemporaryDirectory() as tmp:
            dash = Dashboard(copy.deepcopy(DEFAULT_CONFIG),
                             data_dir=Path(tmp))
            # Niente rete nei test: la mappa e' un calcolo locale.
            stars = dash.stars.stars(
                datetime(2026, 12, 27, 21, 30,
                         tzinfo=ZoneInfo("Europe/Rome")))
            self.assertTrue(stars["available"])
            self.assertGreater(len(stars["stars"]), 80)
            self.assertGreater(len(stars["lines"]), 50)


class DashboardErrorNoticeTests(unittest.TestCase):
    """Nessun avviso sopra le pagine: retry silenzioso, pagine vive."""

    def _files(self):
        root = Path(__file__).resolve().parent.parent
        return (
            (root / "static/index.html").read_text(encoding="utf-8"),
            (root / "static/app.js").read_text(encoding="utf-8"),
            (root / "static/style.css").read_text(encoding="utf-8"),
        )

    def test_no_overlay_banner_or_retry_ui(self):
        html, js, css = self._files()
        for text in (html, js, css):
            self.assertNotIn("Dashboard non risponde", text)
            self.assertNotIn("Riprovo tra poco", text)
            self.assertNotIn("dashboard-error", text)
            self.assertNotIn("dashboard-banner-visible", text)
        self.assertNotIn("showDashboardError", js)
        self.assertNotIn("dashboardHealthOk", js)
        # Il pallino Online/Offline con la scritta resta in alto a
        # destra nella home.
        self.assertIn('id="net-status"', html)
        self.assertIn('class="net-dot"', html)
        self.assertIn('id="net-label"', html)
        self.assertLess(html.index('id="home-place"'),
                        html.index('id="net-status"'))

    def test_silent_auto_retry_and_isolated_pages(self):
        _html, js, _css = self._files()
        # Errore /api/state: nessun avviso, riprova in silenzio ogni
        # 15 secondi, oltre al giro normale ogni 5 minuti.
        self.assertIn("const DASHBOARD_RETRY_SECONDS = 15;", js)
        self.assertIn("scheduleDashboardRetry();", js)
        self.assertIn("setInterval(loadState, 5 * 60 * 1000)", js)
        self.assertIn("function safeRender(fn)", js)
        self.assertIn("safeRender(() => renderWeather", js)
        # Niente doppie richieste sovrapposte, attesa limitata.
        self.assertIn("if (loadStateInFlight) return false;", js)
        self.assertIn("ctrl.abort(), 20000", js)

    def test_state_sections_parallel_and_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            dash = Dashboard(copy.deepcopy(DEFAULT_CONFIG), data_dir=Path(tmp))
            def slow():
                time.sleep(0.35); return {"available": True}
            def broken():
                raise RuntimeError("fonte rotta")
            dash.weather.get = slow
            dash.home.air = slow
            dash.home.lake = broken
            dash.sky.sky = slow
            dash.stars.stars = lambda: {"available": True}
            started = time.monotonic(); state = dash.state()
            self.assertLess(time.monotonic() - started, 0.8)
            self.assertTrue(state["weather"]["available"])
            self.assertFalse(state["lake"]["available"])

    def test_touch_recovery_config_and_maintenance(self):
        html, js, _css = self._files()
        # Navigazione e tre puntini esistono prima della prima
        # risposta, cosi' Config e uscita al desktop sono
        # raggiungibili anche se /api/state non risponde mai.
        self.assertIn("buildPages({}, []);", js)
        self.assertLess(js.index("buildPages({}, []);"),
                        js.index("\nloadState();"))
        self.assertIn('id="maintenance-check"', html)
        # Config si ricarica per conto suo e, se irraggiungibile,
        # offre Riprova ora invece di un Caricamento infinito.
        self.assertIn("loadSettings();", js)
        self.assertIn("config-retry-settings", js)
        self.assertIn("Config non raggiungibile ora", js)
        self.assertIn("settingsLoadFailed = true", js)
        # Uscita al desktop fallita: messaggio chiaro, pulsante attivo.
        self.assertIn("Uscita non riuscita: il programma sul Raspberry",
                      js)
        # I listener statici di manutenzione non si accumulano a ogni
        # buildPages (ora gira anche all'avvio a vuoto).
        self.assertIn('$("#maintenance-check").dataset.bound', js)
        # Cache: versione nuova per CSS e JS.
        self.assertIn("style.css?v=20261229-senza-avviso", html)
        self.assertIn("app.js?v=20261231-standby-navigazione", html)


class NavigationAndStandbyRegressionTests(unittest.TestCase):
    """31/12/2026: menu morto e standby rimasto tutto il giorno.

    Due chiamate a funzioni inesistenti: goTo() invocava la vecchia
    dismissDashboardErrorScreen (menu e swipe morti, tre puntini
    vivi) e inSleepWindow() invocava minutesNow(), mai definita
    (controllo standby in errore ogni 20 secondi, niente risveglio
    automatico al mattino).
    """

    def _js(self):
        root = Path(__file__).resolve().parent.parent
        return (root / "static/app.js").read_text(encoding="utf-8")

    def test_no_calls_to_removed_or_undefined_functions(self):
        js = self._js()
        self.assertNotIn("dismissDashboardErrorScreen", js)
        # minutesNow esiste davvero, non e' solo chiamata.
        self.assertIn("function minutesNow(now = new Date())", js)
        self.assertIn("const current = minutesNow(now);", js)

    def test_standby_always_has_an_automatic_exit(self):
        js = self._js()
        # Niente uscita anticipata che lascia lo standby appeso
        # quando l'interruttore serale e' spento.
        self.assertNotIn(
            "if (!config?.display_sleep?.enabled) return;", js)
        self.assertIn('enterSleep("picture")', js)
        self.assertIn('enterSleep("schedule")', js)
        self.assertIn("function nextSleepEnd(from = new Date())", js)
        self.assertIn("now.getTime() >= sleepWakeAt", js)
        self.assertIn("!config?.display_sleep?.enabled", js)

    def test_display_commands_are_confirmed_and_retried(self):
        js = self._js()
        self.assertIn("data?.hardware !== false", js)
        self.assertIn("[0, 1000, 2000, 4000, 8000]", js)
        self.assertIn("ctrl.abort(), 5000", js)
