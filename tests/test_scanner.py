import json
import tempfile
import unittest
from pathlib import Path
from mutagen.id3 import ID3, APIC, TIT2, UFID
from id3_analyzer.scanner import inspect_mp3, safe_frame_value

class ScannerTests(unittest.TestCase):

    def test_binary_frame_never_contains_payload(self):
        class Fake:
            data = b"SEGRETO_BINARIO"
            desc = "test"

        result = safe_frame_value(Fake())
        self.assertNotIn("SEGRETO_BINARIO", json.dumps(result))
        self.assertEqual(result["data_length"], 15)

    def test_apic_counted_but_not_serialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.mp3"
            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Titolo"]))
            tags.add(APIC(
                encoding=3, mime="image/jpeg", type=3,
                desc="Front cover", data=b"\xff\xd8IMMAGINE_DI_TEST"
            ))
            tags.save(path)

            result = inspect_mp3(path)
            self.assertEqual(result["fields"]["apic_count"], 1)
            self.assertNotIn("APIC", result["frames"])
            serialized = json.dumps(result["frames"])
            self.assertNotIn("IMMAGINE_DI_TEST", serialized)


    def test_musicbrainz_ufid_recording_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ufid.mp3"
            mbid = "12345678-1234-4234-8234-123456789abc"
            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Test"]))
            tags.add(UFID(
                owner="http://musicbrainz.org",
                data=mbid.encode("ascii")
            ))
            tags.save(path)

            result = inspect_mp3(path)
            self.assertEqual(
                result["fields"]["musicbrainz"]["MusicBrainz Recording Id"],
                mbid
            )
            self.assertEqual(result["status"], "OK")

    def test_ufid_wrong_owner_does_not_become_musicbrainz(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "foreign.mp3"
            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Test"]))
            tags.add(UFID(
                owner="https://example.invalid",
                data=b"PAYLOAD_NON_MUSICBRAINZ"
            ))
            tags.save(path)

            result = inspect_mp3(path)
            self.assertNotIn(
                "MusicBrainz Recording Id",
                result["fields"]["musicbrainz"]
            )
            self.assertNotIn(
                "PAYLOAD_NON_MUSICBRAINZ",
                json.dumps(result["frames"])
            )

    def test_invalid_musicbrainz_ufid_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.mp3"
            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Test"]))
            tags.add(UFID(
                owner="http://musicbrainz.org",
                data=bytes([255, 254])
            ))
            tags.save(path)

            result = inspect_mp3(path)
            self.assertNotIn(
                "MusicBrainz Recording Id",
                result["fields"]["musicbrainz"]
            )

if __name__ == "__main__":
    unittest.main()
