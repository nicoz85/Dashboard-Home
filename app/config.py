from __future__ import annotations

import copy
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG = {
    "location_name": "Como",
    "latitude": 45.8081,
    "longitude": 9.0852,
    "timezone": "Europe/Rome",
    "language": "it-IT",
    "demo_mode": False,
    "server": {"host": "127.0.0.1", "port": 8767},
    "refresh": {"state_seconds": 300, "weather_minutes": 30},
    "display": {
        # Sfondo: "auto" = e-ink di giorno e nero di notte,
        # "eink" = sempre grigio carta, "nero" = sempre nero.
        "theme": "auto",
        # Luminosita generale del pannello (retroilluminazione).
        "brightness_percent": 100,
        # Scorrimento automatico pagine e tempo di transizione.
        "auto_slide_enabled": False,
        "auto_slide_seconds": 15,
        # Modalita quadro serale: disabilitata finche' Nico non la attiva.
        "picture_mode": {"enabled": False, "start": "20:00",
                         "end": "23:30", "brightness_percent": 30},
        "auto_home_seconds": 120,
        "show_italian_holidays": True,
        # Festività locali aggiuntive (santi patroni). Per Nico: Como e Milano.
        "local_holidays": [
            {"month": 8, "day": 31, "name": "Sant'Abbondio (patrono di Como)"},
            {"month": 12, "day": 7, "name": "Sant'Ambrogio (patrono di Milano)"},
        ],
        "night_mode": {
            "enabled": True,
            "start": "22:30",
            "end": "07:00",
            "dim_opacity": 0.28,
        },
    },
    # Pagine/moduli visibili in rotazione touch.
    "modules": {
        "lago_aria": True,
        "fine_settimana": True,
        "webcam": True,
        "cielo": True,
        # Mappa circolare delle stelle sopra Como (sempre scura).
        "stelle": True,
        "calendario": True,
        # Attivita spenta di default: libera spazio nella barra pagine;
        # riattivabile da Config, dati conservati.
        "attivita": False,
    },
    # Webcam Valtline selezionate (scatti, non video).
    "webcams": {
        "como": True, "sala-comacina": True, "lenno": False,
        "tremezzo": True, "varenna": False, "bellano": False,
        "colico": False, "domaso": False,
    },
    # Standby serale del pannello: schermo al minimo/spento dalle 20:00,
    # si riaccende toccandolo e torna in standby dopo qualche minuto
    # finche' non arriva l'ora di fine.
    "display_sleep": {
        "enabled": True,
        "start": "23:30",
        "end": "07:00",
        "resleep_minutes": 5,
        "brightness_percent": 5,
    },
    "google": {
        "enabled": False,
        "calendar_ids": ["all"],
        "task_list_id": "@default",
        "credentials_path": "~/.config/dashboard-home/google-client-secret.json",
        "token_path": "~/.config/dashboard-home/google-token.json",
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _normalize_config(config: dict) -> dict:
    """Config vecchia o parziale: sezioni e valori essenziali sani.

    Una config di una versione precedente (chiavi mancanti, tipi
    cambiati, porta come testo) non deve impedire al backend di
    partire sulla 8767: senza backend la dashboard "non si collega".
    Le chiavi sconosciute restano, i valori validi non si toccano.
    """
    for section in ("server", "refresh", "display", "modules",
                    "webcams", "display_sleep", "google"):
        if not isinstance(config.get(section), dict):
            config[section] = copy.deepcopy(DEFAULT_CONFIG[section])
    server = config["server"]
    if not isinstance(server.get("host"), str) or not server["host"]:
        server["host"] = "127.0.0.1"
    try:
        port = int(server.get("port", 8767))
    except (TypeError, ValueError):
        port = 8767
    server["port"] = port if 1 <= port <= 65535 else 8767
    for key in ("location_name", "language"):
        if not isinstance(config.get(key), str) or not config[key]:
            config[key] = DEFAULT_CONFIG[key]
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(str(config.get("timezone") or ""))
    except Exception:
        config["timezone"] = "Europe/Rome"
    for section in ("modules", "webcams"):
        for name, value in list(config[section].items()):
            config[section][name] = bool(value)
    return config


def load_config(path: str | Path | None = None) -> dict:
    """Carica config.json se presente; altrimenti usa i default sicuri."""
    config_path = Path(path).expanduser() if path else PROJECT_ROOT / "config.json"
    if not config_path.exists():
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg["_migrations"] = {"attivita_off_2026": True}
        return _normalize_config(cfg)
    with config_path.open(encoding="utf-8") as handle:
        user_config = json.load(handle)
    if not isinstance(user_config, dict):
        raise ValueError(f"La configurazione in {config_path} deve essere un oggetto JSON")
    merged = deep_merge(DEFAULT_CONFIG, user_config)
    # Migrazione una tantum (2026-12-26): Attivita spenta anche se la
    # config esistente l'aveva attiva; il marcatore evita di rispegnerla
    # se Nico la riattiva da Config.
    migrations = merged.setdefault("_migrations", {})
    if not migrations.get("attivita_off_2026"):
        if isinstance(merged.get("modules"), dict):
            merged["modules"]["attivita"] = False
        migrations["attivita_off_2026"] = True
    return _normalize_config(merged)


def public_config(config: dict) -> dict:
    """Solo i valori che servono al frontend; mai percorsi di credenziali."""
    return {
        "location_name": config.get("location_name", "Como"),
        "timezone": config.get("timezone", "Europe/Rome"),
        "language": config.get("language", "it-IT"),
        "demo_mode": bool(config.get("demo_mode")),
        "refresh": config.get("refresh", {}),
        "display": config.get("display", {}),
        "modules": config.get("modules", {}),
        "webcams": config.get("webcams", {}),
        "display_sleep": config.get("display_sleep", {}),
        "google_enabled": bool(config.get("google", {}).get("enabled")),
    }


# --- Impostazioni modificabili dal pannello (pagina Config) ---------------
# Lista chiusa: dal touch si toccano solo questi valori.
# Credenziali Google e coordinate non sono mai esposte né modificabili qui.
EDITABLE_SETTINGS = {
    # percorso nel config: (tipo, minimo, massimo)
    "display_sleep.enabled": ("bool", None, None),
    "display_sleep.start": ("time", None, None),
    "display_sleep.end": ("time", None, None),
    "display_sleep.brightness_percent": ("int", 0, 50),
    "display_sleep.resleep_minutes": ("int", 1, 30),
    "display.night_mode.enabled": ("bool", None, None),
    "display.night_mode.start": ("time", None, None),
    "display.night_mode.end": ("time", None, None),
    "display.night_mode.dim_percent": ("int", 0, 60),
    "display.theme": ("choice", ("auto", "eink", "nero"), None),
    "display.brightness_percent": ("int", 10, 100),
    "display.auto_slide_enabled": ("bool", None, None),
    "display.auto_slide_seconds": ("int", 5, 120),
    "display.picture_mode.enabled": ("bool", None, None),
    "display.picture_mode.start": ("time", None, None),
    "display.picture_mode.end": ("time", None, None),
    "display.picture_mode.brightness_percent": ("int", 10, 80),
    "display.auto_home_seconds": ("int", 0, 600),
    "display.show_italian_holidays": ("bool", None, None),
}


def _get_path(config: dict, dotted: str):
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set_path(config: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    node = config
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def editable_settings(config: dict) -> dict:
    """Valori correnti delle impostazioni da pannello, in forma piatta."""
    values = {}
    for name, enabled in (config.get("modules") or {}).items():
        values[f"modules.{name}"] = bool(enabled)
    for name, enabled in (config.get("webcams") or {}).items():
        values[f"webcams.{name}"] = bool(enabled)
    for dotted in EDITABLE_SETTINGS:
        if dotted == "display.night_mode.dim_percent":
            opacity = _get_path(config, "display.night_mode.dim_opacity")
            values[dotted] = round((opacity or 0) * 100)
        else:
            values[dotted] = _get_path(config, dotted)
    return values


def apply_settings(config: dict, updates: dict) -> dict:
    """Valida e applica le modifiche dal pannello; solleva ValueError."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("Nessuna impostazione da salvare.")
    for dotted, value in updates.items():
        if dotted.startswith(("modules.", "webcams.")):
            section, _, name = dotted.partition(".")
            if name not in (config.get(section) or {}) or not isinstance(value, bool):
                raise ValueError(f"Impostazione non modificabile: {dotted}")
            _set_path(config, dotted, value)
            continue
        if dotted not in EDITABLE_SETTINGS:
            raise ValueError(f"Impostazione non modificabile: {dotted}")
        kind, low, high = EDITABLE_SETTINGS[dotted]
        if kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{dotted}: serve vero/falso.")
        elif kind == "time":
            parts = str(value).split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts):
                raise ValueError(f"{dotted}: ora non valida.")
            hour, minute = int(parts[0]), int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"{dotted}: ora non valida.")
            value = f"{hour:02d}:{minute:02d}"
        elif kind == "choice":
            if value not in low:
                raise ValueError(f"{dotted}: scelta non valida.")
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{dotted}: serve un numero intero.")
            if not (low <= value <= high):
                raise ValueError(f"{dotted}: fuori intervallo ({low}–{high}).")
        if dotted == "display.night_mode.dim_percent":
            _set_path(config, "display.night_mode.dim_opacity", value / 100)
        else:
            _set_path(config, dotted, value)
    return editable_settings(config)


def save_local_config(config: dict, path: str | Path | None = None) -> Path:
    """Salva nel config.json locale preservando tutto il resto (chiavi incluse)."""
    import os
    import tempfile

    config_path = Path(path).expanduser() if path else PROJECT_ROOT / "config.json"
    existing = {}
    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    merged = deep_merge(existing if isinstance(existing, dict) else {}, config)
    fd, tmp = tempfile.mkstemp(dir=str(config_path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(merged, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, config_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return config_path


# --- Backup configurazione (solo locale, mai su GitHub) -------------------
_SECRET_KEYS = {"chiave_api", "api_key", "token", "password", "secret",
                "credentials_path", "token_path", "latitude", "longitude"}

def sanitized_backup(config: dict) -> dict:
    """Copia per backup senza segreti né coordinate precise.

    La chiave e le coordinate dei luoghi NON entrano nel backup:
    al ripristino vanno reinserite. Il file resta solo sul dispositivo.
    """
    def clean(node):
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items()
                    if k not in _SECRET_KEYS}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return copy.deepcopy(node)
    backup = clean(config)
    backup.pop("google", None)
    return {"tipo": "backup-configurazione-dashboard", "versione": 1,
            "configurazione": backup}
