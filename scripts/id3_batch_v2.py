#!/usr/bin/env python3
import os
import sys
import json
import time
import shutil
import sqlite3
import hashlib
import subprocess
from pathlib import Path
from datetime import datetime
from id3_analyzer.scanner import inspect_mp3

DB = None
REPORT_DIR = None
BACKUP_DIR = None
USB_MOUNT = None
ROOTS = {}
EXCLUDED = ()


def load_config(config_path):
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    required = (
        "database", "report_dir", "backup_dir", "usb_mount",
        "libraries", "excluded_dirs", "read_only", "require_mount"
    )
    missing = [key for key in required if key not in cfg]
    if missing:
        raise ValueError("Chiavi mancanti: " + ", ".join(missing))

    if cfg["read_only"] is not True or cfg["require_mount"] is not True:
        raise ValueError("read_only e require_mount devono essere true")

    for key in ("database", "report_dir", "backup_dir", "usb_mount"):
        if not isinstance(cfg[key], str) or not cfg[key].startswith("/"):
            raise ValueError("Percorso non valido: " + key)

    if not isinstance(cfg["libraries"], list) or not cfg["libraries"]:
        raise ValueError("Nessuna libreria configurata")

    roots = {}
    names = set()
    for item in cfg["libraries"]:
        if not all(isinstance(item.get(k), str) and item[k]
                   for k in ("name", "path", "source")):
            raise ValueError("Configurazione libreria incompleta")
        if not item["path"].startswith("/"):
            raise ValueError("Percorso libreria non assoluto")
        if item["path"] in roots or item["name"] in names:
            raise ValueError("Libreria duplicata")
        roots[item["path"]] = (item["name"], item["source"])
        names.add(item["name"])

    if not isinstance(cfg["excluded_dirs"], list):
        raise ValueError("excluded_dirs deve essere una lista")

    return cfg, roots


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def mount_info(path):
    p = subprocess.run(
        ["findmnt", "-rn", "-M", path, "-o", "TARGET,SOURCE,FSTYPE,OPTIONS"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    if p.returncode:
        raise RuntimeError("Mount non verificabile: " + path)
    fields = p.stdout.strip().split(None, 3)
    if len(fields) != 4:
        raise RuntimeError("Informazioni mount incomplete: " + path)
    return fields


def verify_mounts():
    if not os.path.ismount(USB_MOUNT):
        raise RuntimeError("HDD USB non montato su " + USB_MOUNT)

    for root, (library, expected_source) in ROOTS.items():
        if not os.path.ismount(root):
            raise RuntimeError("NAS non montato: " + root)
        target, source, fstype, options = mount_info(root)
        if target != root or source != expected_source or fstype != "cifs":
            raise RuntimeError("Mount NAS non corrispondente: " + root)
        if "ro" not in options.split(","):
            raise RuntimeError("Mount NAS non in sola lettura: " + root)


def excluded_dir(name):
    low = name.casefold()
    if name.startswith("."):
        return True
    if any(x in low for x in EXCLUDED):
        return True
    # Escludere solo nomi effettivi di cartelle cestino.
    return low in ("trash", "recycle", "recycle bin", "$recycle.bin")


def verify_backup(path, expected_rows):
    uri = path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        rows = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        if integrity != "ok" or rows != expected_rows:
            raise RuntimeError(
                f"Backup non valido: integrity={integrity}, righe={rows}"
            )
    finally:
        con.close()
    return integrity, digest(path)


def main():
    global DB, REPORT_DIR, BACKUP_DIR, USB_MOUNT, ROOTS, EXCLUDED

    if len(sys.argv) not in (2, 3) or sys.argv[1].lower() not in ("audit", "sync"):
        print("USO: id3_batch_v2.py audit|sync [config.json]")
        return 2

    mode = sys.argv[1].lower()
    default_config = Path(__file__).resolve().parents[1] / "config/batch.json"
    config_path = Path(sys.argv[2]) if len(sys.argv) == 3 else default_config

    try:
        cfg, ROOTS = load_config(config_path)
        DB = Path(cfg["database"])
        REPORT_DIR = Path(cfg["report_dir"])
        BACKUP_DIR = Path(cfg["backup_dir"])
        USB_MOUNT = cfg["usb_mount"]
        EXCLUDED = tuple(cfg["excluded_dirs"])
    except Exception as exc:
        print("ERRORE CONFIGURAZIONE:", str(exc))
        return 2
    started = time.monotonic()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report = REPORT_DIR / f"ID3-BATCH-V2-{mode.upper()}-{stamp}.txt"
    log = []
    errors = []
    excluded = []
    visited = 0
    inserted = updated = unchanged = 0
    inspected = []
    missing_paths = []

    def say(message):
        log.append(str(message))

    try:
        verify_mounts()
        if not DB.is_file():
            raise RuntimeError("Database SQLite non disponibile")

        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)

        con = sqlite3.connect(str(DB), timeout=60)
        con.execute("PRAGMA query_only=ON")
        old = {
            r[0]: (r[1], r[2], r[3])
            for r in con.execute(
                "SELECT path,size,mtime_ns,library FROM files"
            )
        }
        con.close()

        say("ID3 INCREMENTAL BATCH V2")
        say("MODALITA: " + mode)
        say("INIZIO: " + now())
        say("RECORD DB INIZIALI: " + str(len(old)))

        seen = set()
        candidates = []

        def walk_error(exc):
            errors.append(("WALK", str(exc)))

        for root, (library, source) in ROOTS.items():
            for base, dirs, files in os.walk(
                root, topdown=True, onerror=walk_error, followlinks=False
            ):
                for name in list(dirs):
                    if excluded_dir(name):
                        excluded.append(os.path.join(base, name))
                        dirs.remove(name)
                dirs.sort()

                for name in files:
                    if not name.lower().endswith(".mp3"):
                        continue
                    path = os.path.join(base, name)
                    try:
                        st = os.stat(path, follow_symlinks=False)
                        if not os.path.isfile(path):
                            continue
                    except OSError as exc:
                        errors.append((path, str(exc)))
                        continue

                    visited += 1
                    seen.add(path)
                    previous = old.get(path)

                    if previous is not None and (
                        previous[0] == st.st_size
                        and previous[1] == st.st_mtime_ns
                    ):
                        unchanged += 1
                    else:
                        candidates.append(
                            (path, st.st_size, st.st_mtime_ns, library)
                        )

                    if visited % 20000 == 0:
                        print(
                            f"SCANSIONE {visited} | "
                            f"CANDIDATI {len(candidates)} | "
                            f"ESCLUSE {len(excluded)}"
                        )

        missing_paths = sorted(set(old) - seen)

        say("FILE TROVATI: " + str(visited))
        say("CANDIDATI NUOVI/MODIFICATI: " + str(len(candidates)))
        say("INVARIATI: " + str(unchanged))
        say("MANCANTI DAL FILESYSTEM: " + str(len(missing_paths)))
        say("CARTELLE ESCLUSE: " + str(len(excluded)))

        for i, item in enumerate(candidates, 1):
            path, size, mtime_ns, library = item
            try:
                result = inspect_mp3(path)
                if result.get("status") != "OK":
                    raise RuntimeError(result.get("error", "Scanner non OK"))

                # Controllo che il file non sia cambiato durante la lettura.
                st = os.stat(path, follow_symlinks=False)
                if st.st_size != size or st.st_mtime_ns != mtime_ns:
                    raise RuntimeError("File modificato durante l'analisi")

                inspected.append((path, size, mtime_ns, library, result))
            except Exception as exc:
                errors.append((path, str(exc)[:500]))

            if i % 500 == 0:
                print(f"ANALISI {i}/{len(candidates)}")

        say("RECORD ANALIZZATI: " + str(len(inspected)))
        say("ERRORI: " + str(len(errors)))

        for path, size, mtime_ns, library in candidates:
            say(("NUOVO" if path not in old else "MODIFICATO")
                + " | " + library + " | " + path)
        for path in missing_paths:
            say("MANCANTE | " + path)
        for path, error in errors:
            say("ERRORE | " + path + " | " + error)
        for path in excluded:
            say("ESCLUSA | " + path)

        # Nessun aggiornamento se la scansione o una lettura è incompleta.
        if mode == "sync" and errors:
            raise RuntimeError(
                "SYNC BLOCCATO: scansione incompleta o errori di lettura"
            )

        if mode == "sync" and inspected:
            db_rows = len(old)
            backup = BACKUP_DIR / f"library-v2-{stamp}.sqlite3"
            free = shutil.disk_usage(BACKUP_DIR).free
            if free < DB.stat().st_size + 50 * 1024 * 1024:
                raise RuntimeError("Spazio insufficiente per backup SQLite")
            if backup.exists():
                raise RuntimeError("Il file di backup esiste già")

            src = sqlite3.connect(str(DB), timeout=60)
            dst = sqlite3.connect(str(backup))
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
                src.close()

            integrity, backup_hash = verify_backup(backup, db_rows)
            say("BACKUP VERIFICATO: " + str(backup))
            say("BACKUP SHA256: " + backup_hash)
            say("BACKUP INTEGRITY: " + integrity)

            con = sqlite3.connect(str(DB), timeout=60)
            try:
                con.execute("PRAGMA foreign_keys=ON")
                con.execute("BEGIN IMMEDIATE")
                cur = con.execute(
                    "INSERT INTO scan_runs(started,status,detail) "
                    "VALUES(?, 'RUNNING', ?)",
                    (now(), "ID3 incremental batch V2")
                )
                run_id = cur.lastrowid

                for path, size, mtime_ns, library, result in inspected:
                    values = (
                        library, size, mtime_ns, result["status"],
                        json.dumps(result.get("fields", {}),
                                   ensure_ascii=False),
                        json.dumps(result.get("frames", {}),
                                   ensure_ascii=False),
                        json.dumps(result.get("anomalies", []),
                                   ensure_ascii=False),
                        result.get("error", ""), run_id, path
                    )
                    if path in old:
                        con.execute("""
                            UPDATE files SET library=?,size=?,mtime_ns=?,
                            status=?,fields_json=?,frames_json=?,
                            anomalies_json=?,error=?,last_seen_run=?
                            WHERE path=?
                        """, values)
                        updated += 1
                    else:
                        con.execute("""
                            INSERT INTO files(
                            library,size,mtime_ns,status,fields_json,
                            frames_json,anomalies_json,error,last_seen_run,path
                            ) VALUES(?,?,?,?,?,?,?,?,?,?)
                        """, values)
                        inserted += 1

                integrity_db = con.execute(
                    "PRAGMA integrity_check"
                ).fetchone()[0]
                if integrity_db != "ok":
                    raise RuntimeError("Database integrity_check fallito")

                con.execute("""
                    UPDATE scan_runs SET finished=?,scanned=?,skipped=?,
                    errors=0,missing=?,status='OK',detail=? WHERE id=?
                """, (
                    now(), inserted + updated, unchanged,
                    len(missing_paths),
                    "Backup=" + backup.name + "; SHA256=" + backup_hash,
                    run_id
                ))
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                con.close()

            say("INSERITI: " + str(inserted))
            say("AGGIORNATI: " + str(updated))
            say("DB INTEGRITY: " + integrity_db)

        say("ESITO: OK")
        return_code = 0

    except Exception as exc:
        say("ERRORE GENERALE: " + str(exc))
        say("ESITO: ANOMALIA")
        return_code = 2

    finally:
        say("FINE: " + now())
        say("DURATA SEC: " + str(round(time.monotonic() - started, 2)))
        try:
            REPORT_DIR.mkdir(parents=True, exist_ok=True)
            report.write_text("\n".join(log) + "\n", encoding="utf-8")
            print("REPORT:", report)
        except Exception as exc:
            print("ERRORE SCRITTURA REPORT:", str(exc))

        print("BATCH V2:", mode.upper())
        print("FILE:", visited, "| CANDIDATI:", len(candidates) if 'candidates' in locals() else 0)
        print("ANALIZZATI:", len(inspected), "| ERRORI:", len(errors))
        print("INSERITI:", inserted, "| AGGIORNATI:", updated)
        print("MANCANTI:", len(missing_paths))
        print("ESCLUSE:", len(excluded))
        print("DURATA:", round(time.monotonic() - started, 1), "sec")
        print("ESITO:", "OK" if return_code == 0 else "ANOMALIA")

    return return_code


if __name__ == "__main__":
    sys.exit(main())
