"""Backup completo scaricabile per il cambio di micro SD.

A differenza del backup senza segreti (app.config.sanitized_backup),
questo file contiene TUTTO cio' che sta solo sul Raspberry e non si
recupera dal repository: configurazione locale completa (chiavi
eventuali, coordinate e luoghi inclusi), impostazioni di pagine,
moduli, aspetto, modalita' quadro, scorrimento e webcam selezionate,
attivita' locali, marcatori di migrazione/stato e, solo se gia'
presenti sul Pi, i file delle credenziali Google nelle posizioni
previste dalla configurazione.

Cache e log rigenerabili (meteo/aria/lago/cielo in memoria,
update-check.json, update.log,
update-status.json) sono esclusi di proposito.

ATTENZIONE: il file puo' contenere chiavi e dati personali. Va
conservato in un posto privato e MAI messo su GitHub, in un
repository pubblico o in chat. Gli endpoint che lo producono o lo
ripristinano sono solo POST e il server ascolta solo su 127.0.0.1.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import DEFAULT_CONFIG, PROJECT_ROOT, deep_merge

PROJECT_NAME = "Dashboard-Home"
BACKUP_TYPE = "backup-completo-dashboard-home"
BACKUP_VERSION = 1
MAX_GOOGLE_FILE_BYTES = 1024 * 1024
MAX_RESTORE_BYTES = 5 * 1024 * 1024

WARNING = (
    "Questo file puo' contenere chiavi e dati personali (coordinate, "
    "luoghi, attivita' e, se presenti, credenziali Google). Conservalo "
    "in un posto privato: MAI su GitHub o in un repository pubblico, "
    "mai in chat."
)

RESTORE_INSTRUCTIONS = [
    "Nuova micro SD: installa Raspberry Pi OS e la Dashboard-Home "
    "seguendo INSTALLAZIONE.txt (sezione cambio micro SD), poi avvia "
    "la dashboard una prima volta.",
    "Copia questo file sul Raspberry (chiavetta USB o rete locale), "
    "per esempio nella cartella personale dell'utente.",
    "Apri la pagina Config della dashboard e tocca \"Ripristina da "
    "backup\": scegli questo file, oppure tocca \"Ripristina copia "
    "sul Raspberry\" se il file e' nella cartella personale.",
    "Conferma col tocco: prima di sovrascrivere, la dashboard salva "
    "una copia di sicurezza della configurazione corrente nella "
    "cartella data del progetto.",
    "A ripristino finito, chiudi e riapri la dashboard dal desktop "
    "(o riavvia il servizio) e controlla in Config che impostazioni, "
    "pagine e webcam siano quelle attese.",
    "Se nel backup c'erano le credenziali Google, vengono rimesse "
    "nelle posizioni previste dalla configurazione con permessi "
    "privati (600); se Google chiede comunque un nuovo collegamento, "
    "rifai la procedura in docs/google-setup.md.",
    WARNING,
]


def backup_filename(when: datetime) -> str:
    return f"backup-completo-dashboard-home-{when:%Y-%m-%d}.json"


def _read_json_file(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _expand_home(raw_path: str, home_dir: Path | None) -> Path:
    """Espande ~ rispetto alla home indicata (sul Pi e' quella vera)."""
    home = Path(home_dir) if home_dir else Path.home()
    if raw_path == "~":
        return home
    if raw_path.startswith("~/"):
        return home / raw_path[2:]
    path = Path(raw_path).expanduser()
    return path if path.is_absolute() else home / path

def _google_files(config: dict, home_dir: Path | None = None) -> dict:
    """Contenuto dei file Google solo se gia' esistono sul Pi.

    Non crea niente e non tocca l'integrazione: legge soltanto le
    posizioni previste dalla configurazione.
    """
    google = config.get("google") or {}
    files = {}
    for key, label in (("credentials_path", "credenziali"),
                       ("token_path", "token")):
        raw_path = str(google.get(key) or "").strip()
        if not raw_path:
            continue
        path = _expand_home(raw_path, home_dir)
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > MAX_GOOGLE_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        entry = {"percorso_configurato": raw_path, "nome_file": path.name}
        try:
            entry["contenuto_json"] = json.loads(text)
        except ValueError:
            entry["contenuto_testo"] = text
        files[label] = entry
    return files


def build_full_backup(config: dict, *, tasks: list, data_dir: Path,
                      version: str = "", when: datetime | None = None,
                      home_dir: Path | None = None) -> dict:
    """Assembla il backup completo (unico file JSON)."""
    tz_name = str(config.get("timezone") or "Europe/Rome")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # fuso non valido in config: non bloccare il backup
        tz = ZoneInfo("Europe/Rome")
    when = when or datetime.now(tz)
    display_state = _read_json_file(Path(data_dir) / "display.json")
    google_files = _google_files(config, home_dir)
    return {
        "tipo": BACKUP_TYPE,
        "versione_backup": BACKUP_VERSION,
        "progetto": PROJECT_NAME,
        "creato_il": when.isoformat(timespec="seconds"),
        "versione_dashboard": version or "sconosciuta",
        "avviso": WARNING,
        "istruzioni_ripristino": list(RESTORE_INSTRUCTIONS),
        # Configurazione locale completa: chiavi eventuali, coordinate,
        # luoghi, moduli/pagine, aspetto, modalita' quadro, scorrimento,
        # webcam selezionate e marcatori _migrations inclusi.
        "configurazione_completa": copy.deepcopy(config),
        "attivita_locali": copy.deepcopy(tasks or []),
        "stato_locale": {
            "marcatori_migrazione": copy.deepcopy(
                config.get("_migrations") or {}),
            "display": display_state if isinstance(display_state, dict) else None,
        },
        "credenziali_google": {
            "presenti": bool(google_files),
            "nota": (
                "File Google trovati sul Raspberry e inclusi: trattali "
                "come password." if google_files else
                "Nessun file di credenziali Google presente sul "
                "Raspberry al momento del backup: niente da includere."),
            "file": google_files,
        },
        "esclusi_perche_rigenerabili": [
            "cache meteo/aria/lago/cielo (in memoria, si riscaricano)",
            "data/update-check.json, data/update.log e data/update-status.json",
            "codice e file del repository GitHub",
        ],
    }


def write_private_json(path: Path, payload) -> Path:
    """Scrittura atomica con permessi 600 (file con dati personali)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def validate_full_backup(payload) -> dict:
    """Valida tipo/progetto/struttura; solleva ValueError in italiano."""
    if not isinstance(payload, dict):
        raise ValueError("Il file scelto non e' un backup valido: "
                         "non ho cambiato niente.")
    if payload.get("tipo") != BACKUP_TYPE:
        raise ValueError(
            "Il file scelto non e' un backup completo Dashboard-Home "
            "(tipo diverso, forse e' il backup senza segreti): "
            "non ho cambiato niente.")
    if payload.get("progetto") != PROJECT_NAME:
        raise ValueError("Il backup appartiene a un altro progetto: "
                         "non ho cambiato niente.")
    config = payload.get("configurazione_completa")
    if not isinstance(config, dict) or not config:
        raise ValueError("Nel backup manca la configurazione completa: "
                         "non ho cambiato niente.")
    tasks = payload.get("attivita_locali", [])
    if not isinstance(tasks, list) or not all(
            isinstance(t, dict) and isinstance(t.get("title"), str)
            for t in tasks):
        raise ValueError("Nel backup le attivita' locali non sono "
                         "leggibili: non ho cambiato niente.")
    google = payload.get("credenziali_google") or {}
    if not isinstance(google, dict) or not isinstance(
            google.get("file") or {}, dict):
        raise ValueError("Nel backup la sezione credenziali Google non "
                         "e' leggibile: non ho cambiato niente.")
    return payload


def _clean_tasks(tasks: list) -> list:
    cleaned = []
    for index, task in enumerate(tasks):
        cleaned.append({
            "id": str(task.get("id") or f"ripristinata-{index + 1}"),
            "title": " ".join(str(task["title"]).split())[:160],
            "done": bool(task.get("done")),
            "created_at": task.get("created_at"),
            "completed_at": task.get("completed_at"),
            "source": str(task.get("source") or "local"),
        })
    return [t for t in cleaned if t["title"]]


def restore_full_backup(payload, *, current_config: dict, data_dir: Path,
                        config_path: Path | None = None,
                        home_dir: Path | None = None,
                        when: datetime | None = None) -> dict:
    """Ripristina config, attivita', stato e file Google dal backup.

    Prima di sovrascrivere salva una copia di sicurezza completa dello
    stato corrente in data/. Porta e host del server restano quelli
    attuali (8767 su 127.0.0.1): un backup non deve spostare la
    dashboard. I file Google vengono rimessi solo dentro la cartella
    personale, nelle posizioni previste dalla configurazione
    ripristinata, con permessi 600.
    """
    validate_full_backup(payload)
    data_dir = Path(data_dir)
    config_path = Path(config_path) if config_path else PROJECT_ROOT / "config.json"
    home_dir = Path(home_dir) if home_dir else Path.home()
    when = when or datetime.now()

    # Copia di sicurezza dello stato corrente, prima di toccare tutto.
    current_tasks = _read_json_file(data_dir / "tasks.json")
    safety = build_full_backup(
        current_config,
        tasks=current_tasks if isinstance(current_tasks, list) else [],
        data_dir=data_dir, home_dir=home_dir,
        version="copia-di-sicurezza-pre-ripristino",
        when=when)
    safety_path = write_private_json(
        data_dir / f"backup-pre-ripristino-{when:%Y-%m-%d-%H%M%S}.json",
        safety)

    # Base = default del progetto, sopra la configurazione del backup:
    # valori vecchi non presenti nel backup non devono sopravvivere.
    restored = deep_merge(DEFAULT_CONFIG,
                          payload["configurazione_completa"])
    # Rispetta la scelta salvata per la pagina Attivita': senza
    # marcatore, al prossimo avvio la migrazione la rispegnerebbe.
    restored.setdefault("_migrations", {}).setdefault(
        "attivita_off_2026", True)
    # Host/porta: sempre quelli correnti, mai quelli del file.
    restored["server"] = copy.deepcopy(
        current_config.get("server") or {"host": "127.0.0.1", "port": 8767})
    write_private_json(config_path, restored)

    tasks = _clean_tasks(payload.get("attivita_locali") or [])
    write_private_json(data_dir / "tasks.json", tasks)

    stato = payload.get("stato_locale") or {}
    if isinstance(stato.get("display"), dict):
        write_private_json(data_dir / "display.json", stato["display"])

    google_restored, google_skipped = [], []
    google_files = (payload.get("credenziali_google") or {}).get("file") or {}
    google_cfg = restored.get("google") or {}
    for label, key in (("credenziali", "credentials_path"),
                       ("token", "token_path")):
        entry = google_files.get(label)
        if not isinstance(entry, dict):
            continue
        raw_path = str(google_cfg.get(key) or entry.get(
            "percorso_configurato") or "").strip()
        if not raw_path:
            google_skipped.append(label)
            continue
        target = _expand_home(raw_path, home_dir)
        try:
            target.resolve().relative_to(home_dir.resolve())
        except ValueError:
            # Mai scrivere credenziali fuori dalla cartella personale.
            google_skipped.append(label)
            continue
        if "contenuto_json" in entry:
            write_private_json(target, entry["contenuto_json"])
        elif isinstance(entry.get("contenuto_testo"), str):
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(target.parent),
                                       suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(entry["contenuto_testo"])
                os.chmod(tmp, 0o600)
                os.replace(tmp, target)
                os.chmod(target, 0o600)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        else:
            google_skipped.append(label)
            continue
        google_restored.append(label)

    message = (
        "Backup completo ripristinato: configurazione, impostazioni e "
        f"{len(tasks)} attivita' locali. Copia di sicurezza dello stato "
        f"precedente in {safety_path}. Chiudi e riapri la dashboard dal "
        "desktop (o riavvia il servizio) per applicare tutto.")
    if google_restored:
        message += (" File Google rimessi al loro posto con permessi "
                    "privati.")
    if google_skipped:
        message += (" Alcuni file Google non sono stati rimessi "
                    "(posizione fuori dalla cartella personale o "
                    "contenuto mancante): se servono, rifai il "
                    "collegamento Google.")
    return {"ok": True, "message": message, "config": restored,
            "tasks": tasks, "safety_copy": str(safety_path),
            "google_restored": google_restored,
            "google_skipped": google_skipped}
