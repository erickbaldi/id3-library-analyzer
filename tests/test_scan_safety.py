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



if __name__ == "__main__":
    unittest.main()
