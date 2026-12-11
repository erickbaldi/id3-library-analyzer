import os
import uuid
import json
import signal
import sqlite3
import time
from pathlib import Path
from collections import Counter
from mutagen.id3 import ID3, ID3NoHeaderError

class ScanInterrupted(RuntimeError):
    pass

FIELDS = {
    "TIT2": "title", "TPE1": "artist", "TPE2": "album_artist",
    "TALB": "album", "TRCK": "track", "TPOS": "disc",
    "TDRC": "date", "TDRL": "release_date", "TDOR": "original_date",
    "TCON": "genre"
}

def text_value(frame):
    value = getattr(frame, "text", None)
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value]
    return str(value)

def safe_frame_value(frame):
    """Serializza metadati senza mai includere payload binari."""
    value = text_value(frame)

    if value is not None:
        metadata = {}
        for attr in ("desc", "lang"):
            v = getattr(frame, attr, None)
            if v is not None:
                metadata[attr] = str(v)
        return {"text": value, **metadata} if metadata else value

    if type(frame).__name__ == "UFID":
        owner = str(getattr(frame, "owner", ""))
        data = getattr(frame, "data", b"")
        if owner == "http://musicbrainz.org" and isinstance(data, bytes):
            try:
                return {"owner": owner, "identifier": data.decode("ascii")}
            except UnicodeDecodeError:
                pass

    url = getattr(frame, "url", None)
    if url is not None:
        return {"url": str(url)}

    metadata = {"frame_class": type(frame).__name__}

    for attr in ("desc", "lang", "mime", "owner", "email"):
        v = getattr(frame, attr, None)
        if v is not None:
            metadata[attr] = str(v)

    data = getattr(frame, "data", None)
    if isinstance(data, (bytes, bytearray, memoryview)):
        metadata["data_length"] = len(data)

    return metadata

MBID_FIELDS = {
    "musicbrainzalbumid",
    "musicbrainzartistid",
    "musicbrainzalbumartistid",
    "musicbrainzreleasegroupid",
    "musicbrainzreleasetrackid",
    "musicbrainzrecordingid",
}

def has_musicbrainz_id(custom):
    """True solo se esiste almeno un MBID UUID riconosciuto e valido."""
    for key, value in custom.items():
        if "".join(ch for ch in str(key).casefold() if ch.isalnum()) not in MBID_FIELDS:
            continue
        values = value if isinstance(value, (list, tuple)) else [value]
        for item in values:
            candidate = str(item).strip()
            try:
                parsed = uuid.UUID(candidate)
            except (ValueError, AttributeError, TypeError):
                continue
            if str(parsed) == candidate.lower():
                return True
    return False


def inspect_mp3(path):
    result = {v: "" for v in FIELDS.values()}
    frames, custom, anomalies = {}, {}, []

    try:
        tags = ID3(str(path))
    except ID3NoHeaderError:
        tags = None
        anomalies.append("ID3_TAG_MISSING")
    except Exception as exc:
        return {
            "status": "ERROR", "error": str(exc)[:500],
            "fields": result, "frames": {},
            "anomalies": ["ID3_READ_ERROR"]
        }

    counts = Counter()

    if tags is not None:
        for key, frame in tags.items():
            frame_id = getattr(frame, "FrameID", key.split(":")[0])
            counts[frame_id] += 1

            # Le copertine sono conteggiate ma mai serializzate.
            if frame_id == "APIC":
                continue

            value = safe_frame_value(frame)
            frames.setdefault(frame_id, []).append(value)

            if frame_id in FIELDS:
                values = text_value(frame)
                if values is not None:
                    if not isinstance(values, list):
                        values = [values]
                    result[FIELDS[frame_id]] = " / ".join(values)

            if frame_id == "UFID":
                owner = str(getattr(frame, "owner", ""))
                raw = getattr(frame, "data", b"")
                if owner == "http://musicbrainz.org" and isinstance(raw, bytes):
                    try:
                        custom["MusicBrainz Recording Id"] = raw.decode("ascii")
                    except UnicodeDecodeError:
                        pass

            if frame_id == "TXXX":
                desc = str(getattr(frame, "desc", "")).strip()
                custom[desc] = text_value(frame)

    result["musicbrainz"] = custom
    result["frame_counts"] = dict(counts)
    result["apic_count"] = counts.get("APIC", 0)
    result["comment_count"] = counts.get("COMM", 0)
    result["uslt_count"] = counts.get("USLT", 0)
    result["sylt_count"] = counts.get("SYLT", 0)

    if not result["title"]:
        anomalies.append("MISSING_TITLE")
    if not result["artist"]:
        anomalies.append("MISSING_ARTIST")
    if not result["album"]:
        anomalies.append("MISSING_ALBUM")
    if not result["track"]:
        anomalies.append("MISSING_TRACK")
    elif not str(result["track"]).split("/")[0].strip().isdigit():
        anomalies.append("INVALID_TRACK")
    if not result["album_artist"]:
        anomalies.append("MISSING_ALBUM_ARTIST")
    if not result["date"]:
        anomalies.append("MISSING_TDRC")
    if not has_musicbrainz_id(custom):
        anomalies.append("NO_TXXX_MUSICBRAINZ_DATA")

    return {
        "status": "OK", "error": "", "fields": result,
        "frames": frames, "anomalies": anomalies
    }


def commit_sqlite(con, attempts=4):
    """Retry limitati per lock transitori SQLite."""
    for attempt in range(attempts):
        try:
            con.commit()
            return
        except sqlite3.OperationalError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            locked = (
                code is not None
                and (code & 0xFF) in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED
                )
            ) or "database is locked" in str(exc).lower()

            if not locked or attempt == attempts - 1:
                raise

            delay = 1 << attempt
            print(
                f"SQLITE LOCK: tentativo {attempt + 1}/{attempts}, "
                f"attesa {delay}s",
                flush=True
            )
            time.sleep(delay)


def acquire_scan_lock(path):
    """Lock esclusivo locale DietPi, indipendente dal volume NTFS."""
    import fcntl

    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")

    try:
        fcntl.flock(
            handle.fileno(),
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )
    except BlockingIOError:
        handle.close()
        raise RuntimeError(
            "SCANNER GIA' ATTIVO: lock occupato: " + str(lock_path)
        )

    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()) + "\n")
    handle.flush()
    return handle


def init_db(db):
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=15)
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("PRAGMA synchronous=FULL")
    con.execute("PRAGMA busy_timeout=15000")

    con.executescript("""
    CREATE TABLE IF NOT EXISTS files (
      path TEXT PRIMARY KEY, library TEXT, size INTEGER, mtime_ns INTEGER,
      status TEXT, fields_json TEXT, frames_json TEXT, anomalies_json TEXT,
      error TEXT, last_seen_run INTEGER
    );
    CREATE TABLE IF NOT EXISTS scan_runs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT, finished TEXT,
      scanned INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
      errors INTEGER DEFAULT 0, missing INTEGER DEFAULT 0,
      status TEXT DEFAULT 'RUNNING', detail TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_files_library ON files(library);
    CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
    """)
    columns = {
        row[1] for row in con.execute("PRAGMA table_info(scan_runs)")
    }
    if "status" not in columns:
        con.execute(
            "ALTER TABLE scan_runs ADD COLUMN status TEXT DEFAULT 'RUNNING'"
        )
    if "detail" not in columns:
        con.execute("ALTER TABLE scan_runs ADD COLUMN detail TEXT")
    commit_sqlite(con)
    return con

def _run_scan_locked(config):
    libraries = config["libraries"]
    names = [lib["name"] for lib in libraries]

    if not libraries or len(names) != len(set(names)):
        raise ValueError("Configurazione librerie vuota o con nomi duplicati")

    # Preflight: impedisce scansioni su mount CIFS assenti.
    for lib in libraries:
        root = Path(lib["path"])
        if not root.is_dir():
            raise RuntimeError("Libreria non accessibile: " + str(root))
        if config.get("require_mount", False) and not os.path.ismount(root):
            raise RuntimeError("MOUNT ASSENTE: " + str(root))

    db_path = Path(config["database"])
    report_dir = Path(config["report_dir"])
    report_dir.mkdir(parents=True, exist_ok=True)

    con = init_db(db_path)

    # Le vecchie RUNNING vengono segnalate, mai corrette automaticamente.
    previous_runs = con.execute(
        "SELECT id,started FROM scan_runs WHERE status='RUNNING'"
    ).fetchall()
    for previous_id, previous_started in previous_runs:
        print(
            "ATTENZIONE: SCANSIONE PRECEDENTE RUNNING:",
            previous_id, previous_started, flush=True
        )

    started = time.strftime("%Y-%m-%d %H:%M:%S")
    run_id = con.execute(
        "INSERT INTO scan_runs(started) VALUES(?)", (started,)
    ).lastrowid
    commit_sqlite(con)

    scanned = skipped = errors = 0
    traversal_errors = 0
    completed_libraries = []
    incomplete_libraries = []
    started_at = time.time()
    previous_signal_handlers = {}

    def handle_scan_signal(signum, frame):
        try:
            signal_name = signal.Signals(signum).name
        except ValueError:
            signal_name = str(signum)
        raise ScanInterrupted("Interruzione ricevuta: " + signal_name)

    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous_signal_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, handle_scan_signal)

        for lib in libraries:
            root = Path(lib["path"])
            library_name = lib["name"]
            library_errors = 0

            print("LIBRERIA:", library_name, root, flush=True)

            def walk_error(exc):
                nonlocal traversal_errors, errors, library_errors
                traversal_errors += 1
                library_errors += 1
                errors += 1
                print("ERRORE DIRECTORY:", str(exc)[:300], flush=True)

            for current, dirs, files in os.walk(
                root, followlinks=False, onerror=walk_error
            ):
                # Non escludere directory nascoste: potrebbero contenere MP3.
                # Le directory simboliche non vengono percorse; la libreria
                # viene dichiarata incompleta per evitare falsi MISSING.
                symlink_dirs = [
                    d for d in dirs if (Path(current) / d).is_symlink()
                ]
                if symlink_dirs:
                    library_errors += len(symlink_dirs)
                    traversal_errors += len(symlink_dirs)
                    errors += len(symlink_dirs)
                    print(
                        "ATTENZIONE DIRECTORY SIMBOLICHE:",
                        len(symlink_dirs),
                        "LIBRERIA INCOMPLETA",
                        flush=True
                    )
                    dirs[:] = [d for d in dirs if d not in symlink_dirs]

                for name in files:
                    if Path(name).suffix.lower() not in config.get(
                        "extensions", [".mp3"]
                    ):
                        continue

                    path = Path(current) / name

                    try:
                        st = path.stat()
                    except OSError as exc:
                        errors += 1
                        traversal_errors += 1
                        library_errors += 1
                        print(
                            "ERRORE ACCESSO:", str(path), str(exc)[:200],
                            flush=True
                        )
                        continue

                    try:
                        old = con.execute(
                            "SELECT size,mtime_ns,status FROM files WHERE path=?",
                            (str(path),)
                        ).fetchone()

                        if old and old[:2] == (
                            st.st_size, st.st_mtime_ns
                        ) and old[2] != "MISSING":
                            con.execute(
                                """UPDATE files SET last_seen_run=?,library=?
                                   WHERE path=?""",
                                (run_id, library_name, str(path))
                            )
                            skipped += 1
                            continue

                        data = inspect_mp3(path)
                        if data["status"] == "ERROR":
                            errors += 1
                            library_errors += 1
                            print(
                                "ERRORE TAG:", str(path),
                                str(data.get("error", ""))[:200],
                                flush=True
                            )

                        con.execute("""
                        INSERT INTO files(
                          path,library,size,mtime_ns,status,fields_json,
                          frames_json,anomalies_json,error,last_seen_run
                        ) VALUES(?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(path) DO UPDATE SET
                          library=excluded.library,size=excluded.size,
                          mtime_ns=excluded.mtime_ns,status=excluded.status,
                          fields_json=excluded.fields_json,
                          frames_json=excluded.frames_json,
                          anomalies_json=excluded.anomalies_json,
                          error=excluded.error,
                          last_seen_run=excluded.last_seen_run
                        """, (
                            str(path), library_name, st.st_size, st.st_mtime_ns,
                            data["status"],
                            json.dumps(data["fields"], ensure_ascii=False),
                            json.dumps(data["frames"], ensure_ascii=False),
                            json.dumps(data["anomalies"], ensure_ascii=False),
                            data["error"], run_id
                        ))
                        scanned += 1

                        if (scanned + skipped) % 1000 == 0:
                            commit_sqlite(con)
                            print(
                                "PROGRESSO:", scanned + skipped,
                                "| NUOVI/MODIFICATI:", scanned,
                                "| INVARIATI:", skipped,
                                flush=True
                            )

                    except OSError as exc:
                        errors += 1
                        traversal_errors += 1
                        library_errors += 1
                        print(
                            "ERRORE LETTURA:", str(path), str(exc)[:200],
                            flush=True
                        )

                commit_sqlite(con)

            if library_errors == 0:
                con.execute("""
                  UPDATE files SET status='MISSING'
                  WHERE library=? AND last_seen_run != ?
                    AND status != 'MISSING'
                """, (library_name, run_id))
                completed_libraries.append(library_name)
                print("CONTROLLO MISSING:", library_name, "COMPLETO", flush=True)
            else:
                incomplete_libraries.append(library_name)
                print(
                    "CONTROLLO MISSING:", library_name,
                    "SALTATO - SCANSIONE INCOMPLETA",
                    flush=True
                )

            commit_sqlite(con)

        missing = con.execute(
            "SELECT COUNT(*) FROM files WHERE status='MISSING'"
        ).fetchone()[0]

        finished = time.strftime("%Y-%m-%d %H:%M:%S")
        con.execute("""
          UPDATE scan_runs SET finished=?,scanned=?,skipped=?,
          errors=?,missing=?,status=?,detail=NULL WHERE id=?
        """, (
            finished, scanned, skipped, errors, missing,
            "PARTIAL" if incomplete_libraries else "COMPLETED",
            run_id
        ))
        commit_sqlite(con)

        total = con.execute(
            "SELECT COUNT(*) FROM files"
        ).fetchone()[0]

        statuses = dict(con.execute(
            "SELECT status,COUNT(*) FROM files GROUP BY status"
        ).fetchall())

        # Aggregazione JSON1 eseguita da SQLite, senza decodificare
        # individualmente tutti i JSON in Python.
        anomaly_counts = Counter()
        invalid_json = con.execute("""
          SELECT COUNT(*) FROM files
          WHERE status='OK' AND anomalies_json IS NOT NULL
            AND json_valid(anomalies_json)=0
        """).fetchone()[0]

        for anomaly, count in con.execute("""
          SELECT j.value,COUNT(*)
          FROM files AS f,
          json_each(
            CASE WHEN json_valid(f.anomalies_json)
                 THEN f.anomalies_json ELSE '[]' END
          ) AS j
          WHERE f.status='OK'
          GROUP BY j.value
        """):
            anomaly_counts[str(anomaly)] = count

        if invalid_json:
            anomaly_counts["INVALID_ANOMALY_JSON"] = invalid_json

        stamp = time.strftime("%Y%m%d-%H%M%S")
        report = report_dir / f"AUDIT-ID3-{stamp}.txt"

        with report.open("w", encoding="utf-8") as out:
            out.write("ID3 LIBRARY ANALYZER - INVENTARIO\n")
            out.write(f"INIZIO: {started}\nFINE: {finished}\n")
            out.write(f"FILE TOTALI DATABASE: {total}\n")
            out.write(f"NUOVI/MODIFICATI: {scanned}\nINVARIATI: {skipped}\n")
            out.write(f"ERRORI: {errors}\nMISSING: {missing}\n")
            out.write(
                "CONTROLLO COMPLETEZZA: "
                + ("COMPLETO\n" if not incomplete_libraries else "INCOMPLETO\n")
            )
            out.write("\nLIBRERIE COMPLETE:\n")
            for name in completed_libraries:
                out.write(f"{name}\n")
            out.write("\nLIBRERIE INCOMPLETE:\n")
            for name in incomplete_libraries:
                out.write(f"{name}\n")
            out.write("\nSTATI:\n")
            for k, v in sorted(statuses.items()):
                out.write(f"{k}: {v}\n")
            out.write("\nANOMALIE:\n")
            for k, v in anomaly_counts.most_common():
                out.write(f"{k}: {v}\n")
            out.write("\nLIBRERIE NEL DATABASE:\n")
            for row in con.execute(
                "SELECT library,COUNT(*) FROM files GROUP BY library"
            ):
                out.write(f"{row[0]}: {row[1]}\n")

        print("SCANSIONE COMPLETATA")
        print("FILE DATABASE:", total)
        print("NUOVI/MODIFICATI:", scanned, "INVARIATI:", skipped)
        print("ERRORI:", errors, "NON PRESENTI:", missing)
        print("LIBRERIE COMPLETE:", len(completed_libraries))
        print("LIBRERIE INCOMPLETE:", len(incomplete_libraries))
        print("DURATA_SEC:", round(time.time() - started_at, 1))
        print("REPORT:", report)
        return report

    except Exception as exc:
        try:
            con.rollback()
            con.execute("""
              UPDATE scan_runs
              SET finished=?,status='FAILED',detail=?
              WHERE id=?
            """, (
                time.strftime("%Y-%m-%d %H:%M:%S"),
                (type(exc).__name__ + ": " + str(exc))[:1000],
                run_id
            ))
            commit_sqlite(con)
        except Exception as recovery_exc:
            print(
                "ERRORE RECUPERO STATO FAILED:",
                type(recovery_exc).__name__,
                str(recovery_exc)[:500],
                flush=True
            )
            try:
                con.rollback()
            except Exception as rollback_exc:
                print(
                    "ERRORE ROLLBACK:",
                    str(rollback_exc)[:300],
                    flush=True
                )

        # Report diagnostico indipendente dal report di audit finale.
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            failure_report = report_dir / (
                f"SCAN-ERROR-{stamp}-RUN-{run_id}.txt"
            )
            with failure_report.open("w", encoding="utf-8") as out:
                out.write("ID3 LIBRARY ANALYZER - SCANSIONE INTERROTTA/ERRORE\n")
                out.write(f"RUN ID: {run_id}\n")
                out.write(f"INIZIO: {started}\n")
                out.write(
                    "FINE: " + time.strftime("%Y-%m-%d %H:%M:%S") + "\n"
                )
                out.write(
                    f"ECCEZIONE: {type(exc).__name__}: {exc}\n"
                )
                out.write(f"NUOVI/MODIFICATI: {scanned}\n")
                out.write(f"INVARIATI: {skipped}\n")
                out.write(f"ERRORI: {errors}\n")
                out.write(
                    "LIBRERIE COMPLETE: "
                    + ", ".join(completed_libraries) + "\n"
                )
                out.write(
                    "LIBRERIE INCOMPLETE: "
                    + ", ".join(incomplete_libraries) + "\n"
                )
                out.write(
                    f"DURATA SEC: {time.time() - started_at:.1f}\n"
                )
            print("REPORT ERRORE:", failure_report, flush=True)
        except Exception as report_exc:
            print(
                "ERRORE SCRITTURA REPORT:",
                str(report_exc)[:500], flush=True
            )
        raise

    finally:
        for sig, old_handler in previous_signal_handlers.items():
            signal.signal(sig, old_handler)
        con.close()


def run_scan(config):
    lock_path = config.get(
        "lock_file", "/run/lock/id3-library-analyzer.lock"
    )
    lock = acquire_scan_lock(lock_path)
    try:
        print(
            "LOCK SCANNER ACQUISITO | PID:",
            os.getpid(),
            flush=True
        )
        return _run_scan_locked(config)
    finally:
        import fcntl
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()
        print("LOCK SCANNER RILASCIATO", flush=True)
