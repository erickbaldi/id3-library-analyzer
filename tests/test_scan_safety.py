import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from mutagen.id3 import ID3, TIT2
from id3_analyzer.scanner import run_scan


class ScanSafetyTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.db = self.base / "library.sqlite3"
        self.reports = self.base / "reports"
        self.reports.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def make_mp3(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tags = ID3()
        tags.add(TIT2(encoding=3, text=["Test"]))
        tags.save(path)

    def scan(self, libraries):
        return run_scan({
            "libraries": [
                {"name": name, "path": str(path)}
                for name, path in libraries
            ],
            "database": str(self.db),
            "report_dir": str(self.reports),
            "extensions": [".mp3"],
            "read_only": True,
            "require_mount": False
        })

    def status(self, path):
        with sqlite3.connect(self.db) as con:
            row = con.execute(
                "SELECT status FROM files WHERE path=?", (str(path),)
            ).fetchone()
        return row[0] if row else None

    def test_hidden_directory_is_scanned(self):
        root = self.base / "lib"
        track = root / ".hidden" / "track.mp3"
        self.make_mp3(track)

        self.scan([("ERICK1", root)])

        self.assertEqual(self.status(track), "OK")

    def test_missing_is_limited_to_scanned_library(self):
        lib1 = self.base / "lib1"
        lib2 = self.base / "lib2"
        track1 = lib1 / "track1.mp3"
        track2 = lib2 / "track2.mp3"
        self.make_mp3(track1)
        self.make_mp3(track2)

        self.scan([("ERICK1", lib1), ("ERICK2", lib2)])
        track2.unlink()

        # Scansione ERICK1 soltanto: ERICK2 non deve diventare MISSING.
        self.scan([("ERICK1", lib1)])
        self.assertEqual(self.status(track2), "OK")

        # Scansione completa ERICK2: ora il file deve diventare MISSING.
        self.scan([("ERICK2", lib2)])
        self.assertEqual(self.status(track2), "MISSING")

    def test_symlink_directory_makes_library_incomplete(self):
        root = self.base / "lib"
        linked = root / "linked"
        track = linked / "track.mp3"
        self.make_mp3(track)

        self.scan([("ERICK1", root)])
        self.assertEqual(self.status(track), "OK")

        target = self.base / "target"
        target.mkdir()
        linked.rename(root / "old")
        (root / "old").rename(linked)
        import shutil
        shutil.rmtree(linked)
        linked.symlink_to(target, target_is_directory=True)

        report = self.scan([("ERICK1", root)])

        self.assertEqual(self.status(track), "OK")
        self.assertIn("INCOMPLETO", report.read_text(encoding="utf-8"))


    def test_id3_error_keeps_other_library_running(self):
        import id3_analyzer.scanner as scanner

        lib1 = self.base / "lib1"
        lib2 = self.base / "lib2"
        bad = lib1 / "bad.mp3"
        good = lib2 / "good.mp3"
        self.make_mp3(bad)
        self.make_mp3(good)

        original = scanner.inspect_mp3

        def simulated(path):
            if Path(path) == bad:
                return {
                    "status": "ERROR", "error": "errore simulato",
                    "fields": {}, "frames": {},
                    "anomalies": ["ID3_READ_ERROR"]
                }
            return original(path)

        with patch("id3_analyzer.scanner.inspect_mp3", side_effect=simulated):
            self.scan([("ERICK1", lib1), ("ERICK2", lib2)])

        self.assertEqual(self.status(bad), "ERROR")
        self.assertEqual(self.status(good), "OK")

        with sqlite3.connect(self.db) as con:
            status = con.execute(
                "SELECT status FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
        self.assertEqual(status, "PARTIAL")

    def test_unexpected_exception_marks_run_failed(self):
        root = self.base / "lib"
        root.mkdir()

        with patch(
            "id3_analyzer.scanner.os.walk",
            side_effect=RuntimeError("errore simulato")
        ):
            with self.assertRaises(RuntimeError):
                self.scan([("ERICK1", root)])

        with sqlite3.connect(self.db) as con:
            row = con.execute(
                "SELECT status,detail FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()

        self.assertEqual(row[0], "FAILED")
        self.assertIn("errore simulato", row[1])

        reports = list(self.reports.glob("SCAN-ERROR-*.txt"))
        self.assertEqual(len(reports), 1)
        report_text = reports[0].read_text()
        self.assertIn("errore simulato", report_text)
        self.assertIn("RUN ID: ", report_text)
        self.assertNotIn(r"\\n", report_text)
        self.assertGreaterEqual(len(report_text.splitlines()), 8)

    def test_sigterm_marks_run_failed_and_writes_report(self):
        import os
        import signal

        root = self.base / "lib"
        root.mkdir()
        original_handler = signal.getsignal(signal.SIGTERM)

        def terminate_scan(*args, **kwargs):
            os.kill(os.getpid(), signal.SIGTERM)

        with patch(
            "id3_analyzer.scanner.os.walk",
            side_effect=terminate_scan
        ):
            with self.assertRaisesRegex(RuntimeError, "SIGTERM"):
                self.scan([("ERICK1", root)])

        with sqlite3.connect(self.db) as con:
            row = con.execute(
                "SELECT status,detail FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()

        self.assertEqual(row[0], "FAILED")
        self.assertIn("SIGTERM", row[1])
        self.assertEqual(signal.getsignal(signal.SIGTERM), original_handler)

        reports = list(self.reports.glob("SCAN-ERROR-*.txt"))
        self.assertEqual(len(reports), 1)
        report_text = reports[0].read_text()
        self.assertIn("SIGTERM", report_text)
        self.assertNotIn(r"\\n", report_text)
        self.assertGreaterEqual(len(report_text.splitlines()), 8)

    def test_legacy_scan_runs_schema_migrates(self):
        with sqlite3.connect(self.db) as con:
            con.execute("""
                CREATE TABLE scan_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started TEXT, finished TEXT,
                    scanned INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
                    errors INTEGER DEFAULT 0, missing INTEGER DEFAULT 0
                )
            """)

        root = self.base / "lib"
        root.mkdir()
        self.scan([("ERICK1", root)])

        with sqlite3.connect(self.db) as con:
            columns = {
                row[1] for row in con.execute("PRAGMA table_info(scan_runs)")
            }
            status = con.execute(
                "SELECT status FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]

        self.assertIn("status", columns)
        self.assertIn("detail", columns)
        self.assertEqual(status, "COMPLETED")



    def test_incremental_skips_unchanged_files(self):
        import os
        import id3_analyzer.scanner as scanner

        root = self.base / "incremental"
        track = root / "track.mp3"
        new_track = root / "new_track.mp3"
        self.make_mp3(track)

        self.scan([("ERICK1", root)])

        # La seconda scansione non deve leggere nuovamente il file.
        with patch(
            "id3_analyzer.scanner.inspect_mp3",
            wraps=scanner.inspect_mp3
        ) as mocked:
            self.scan([("ERICK1", root)])
            mocked.assert_not_called()

        with sqlite3.connect(self.db) as con:
            row = con.execute(
                "SELECT scanned, skipped FROM scan_runs "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row, (0, 1))

        # Modifica forzata del timestamp e aggiunta di un nuovo file.
        self.make_mp3(track)
        st = track.stat()
        os.utime(track, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        self.make_mp3(new_track)

        with patch(
            "id3_analyzer.scanner.inspect_mp3",
            wraps=scanner.inspect_mp3
        ) as mocked:
            self.scan([("ERICK1", root)])
            self.assertEqual(mocked.call_count, 2)

        with sqlite3.connect(self.db) as con:
            row = con.execute(
                "SELECT scanned, skipped FROM scan_runs "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row, (2, 0))
        self.assertEqual(self.status(track), "OK")
        self.assertEqual(self.status(new_track), "OK")

    def test_traversal_error_prevents_false_missing(self):
        root = self.base / "incomplete"
        track = root / "track.mp3"
        self.make_mp3(track)
        self.scan([("ERICK1", root)])

        def failing_walk(path, followlinks=False, onerror=None):
            if onerror:
                onerror(PermissionError("errore CIFS simulato"))
            yield str(root), [], []

        with patch(
            "id3_analyzer.scanner.os.walk",
            side_effect=failing_walk
        ):
            report = self.scan([("ERICK1", root)])

        self.assertEqual(self.status(track), "OK")
        self.assertIn("INCOMPLETO", report.read_text(encoding="utf-8"))

        with sqlite3.connect(self.db) as con:
            status = con.execute(
                "SELECT status FROM scan_runs ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
        self.assertEqual(status, "PARTIAL")


if __name__ == "__main__":
    unittest.main()
