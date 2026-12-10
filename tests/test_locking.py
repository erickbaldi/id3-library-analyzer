import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from id3_analyzer.scanner import (
    acquire_scan_lock,
    commit_sqlite,
    run_scan,
)


class LockingTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lock_path = Path(self.tmp.name) / "scanner.lock"

    def tearDown(self):
        self.tmp.cleanup()

    def test_second_scanner_rejected(self):
        lock = acquire_scan_lock(self.lock_path)
        try:
            with self.assertRaisesRegex(RuntimeError, "GIA' ATTIVO"):
                run_scan({"lock_file": str(self.lock_path)})
        finally:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()

    def test_lock_available_after_release(self):
        first = acquire_scan_lock(self.lock_path)
        import fcntl
        fcntl.flock(first.fileno(), fcntl.LOCK_UN)
        first.close()

        second = acquire_scan_lock(self.lock_path)
        self.assertTrue(second.closed is False)
        fcntl.flock(second.fileno(), fcntl.LOCK_UN)
        second.close()

    @patch("id3_analyzer.scanner.time.sleep")
    def test_commit_retries_then_succeeds(self, sleep):
        con = Mock()
        con.commit.side_effect = [
            sqlite3.OperationalError("database is locked"),
            sqlite3.OperationalError("database is locked"),
            None,
        ]

        commit_sqlite(con)

        self.assertEqual(con.commit.call_count, 3)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [1, 2],
        )

    @patch("id3_analyzer.scanner.time.sleep")
    def test_commit_fails_after_four_attempts(self, sleep):
        con = Mock()
        con.commit.side_effect = sqlite3.OperationalError(
            "database is locked"
        )

        with self.assertRaisesRegex(
            sqlite3.OperationalError, "database is locked"
        ):
            commit_sqlite(con)

        self.assertEqual(con.commit.call_count, 4)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [1, 2, 4],
        )


if __name__ == "__main__":
    unittest.main()
