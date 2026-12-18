from datetime import datetime, timezone
from email.utils import format_datetime

from id3_analyzer.musicbrainz import norm, lucene, retry_delay


def test_norm_unicode_and_case():
    assert norm("  BÉTÖVEN   ROCK  ") == "betoven rock"


def test_norm_none():
    assert norm(None) == ""


def test_lucene_legacy_compatibility():
    assert lucene(r'A\B "C"') == r'A\\B \"C\"'
    assert lucene("AC/DC + Rock") == "AC/DC + Rock"


def test_retry_delay_integer_header():
    class Response:
        headers = {"Retry-After": "12"}

    assert retry_delay(Response(), 2) == 12


def test_retry_delay_http_date():
    class Response:
        headers = {}

    current = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    Response.headers = {
        "Retry-After": format_datetime(
            datetime(2026, 12, 18, 12, 0, 10, tzinfo=timezone.utc)
        )
    }

    assert retry_delay(Response(), 1, now=current) == 10


def test_retry_delay_exponential_fallback():
    class Response:
        headers = {}

    assert retry_delay(Response(), 3) == 8


def test_norm_match_legacy_compatibility():
    from id3_analyzer.musicbrainz import norm_match

    assert norm_match("AC/DC") == "ac dc"
    assert norm_match("Guns N' Roses") == "guns n roses"
    assert norm_match("Ænima") == "nima"
    assert norm_match("Live: 1991/1992") == "live 1991 1992"


def test_norm_tracks_legacy_compatibility():
    from id3_analyzer.musicbrainz import norm_tracks

    assert norm_tracks("AC/DC") == "ac dc"
    assert norm_tracks("Guns N' Roses") == "guns n roses"
    assert norm_tracks("Mötley Crüe") == "motley crue"
    assert norm_tracks("Straße") == "strasse"
    assert norm_tracks("Live—1991") == "live 1991"




def test_retry_delay_legacy_bounds():
    class Response:
        headers = {"Retry-After": "1"}

    assert retry_delay(Response(), 2) == 2

    Response.headers = {"Retry-After": "999"}
    assert retry_delay(Response(), 2) == 120


def test_retry_delay_legacy_fallback():
    class Response:
        headers = {}

    assert retry_delay(Response(), 3) == 8


def test_retry_delay_expired_http_date_minimum():
    class Response:
        headers = {}

    current = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    Response.headers = {
        "Retry-After": format_datetime(
            datetime(2026, 12, 18, 11, 59, 50, tzinfo=timezone.utc)
        )
    }

    assert retry_delay(Response(), 1, now=current) == 2


def test_retry_delay_http_date_maximum():
    class Response:
        headers = {}

    current = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
    Response.headers = {
        "Retry-After": format_datetime(
            datetime(2026, 12, 18, 12, 10, tzinfo=timezone.utc)
        )
    }

    assert retry_delay(Response(), 1, now=current) == 120


def test_retry_delay_invalid_header_fallback():
    class Response:
        headers = {"Retry-After": "invalid"}

    assert retry_delay(Response(), 3) == 8


def test_local_key_legacy_compatibility():
    from id3_analyzer.musicbrainz import local_key

    assert local_key("Guns N' Roses", "Use Your Illusion") == (
        "guns n roses", "use your illusion"
    )


def test_release_tracks_legacy_compatibility():
    from id3_analyzer.musicbrainz import release_tracks

    data = {
        "media": [{
            "position": 1,
            "tracks": [
                {"title": "Welcome", "recording": {"title": "Alternate"}},
                {"recording": {"title": "Don't Cry"}}
            ]
        }]
    }

    assert release_tracks(data) == [
        ("1", "welcome", "Welcome"),
        ("1", "dont cry", "Don't Cry")
    ]


def test_similarity_legacy_compatibility():
    from id3_analyzer.musicbrainz import similarity

    local = [("1", "alpha"), ("1", "beta")]
    remote = [("1", "alpha"), ("1", "gamma")]

    assert similarity(local, remote) == (50.0, 50.0, 1, 50.0)
    assert similarity([], remote) == (0, 0, 0, 0)


def test_compare_disc_duplicates():
    from id3_analyzer.musicbrainz import compare_disc

    local = [("1", "alpha"), ("1", "alpha"), ("1", "beta")]
    remote = [("1", "alpha"), ("1", "gamma")]

    result = compare_disc(local, remote)

    assert result[2] == 1
    assert result[4] == ["alpha", "beta"]
    assert result[5] == ["gamma"]


def test_path_disc_legacy_compatibility():
    from id3_analyzer.musicbrainz import path_disc

    assert path_disc("/Music/Disc 02/track.mp3") == "2"
    assert path_disc("/Music/track.mp3", "03/12") == "3"
    assert path_disc("/Music/Album - 201 - Title.mp3") == "2"
    assert path_disc("/Music/track.mp3", "") == ""


def test_track_number_legacy_compatibility():
    from id3_analyzer.musicbrainz import track_number

    assert track_number("03/12") == 3
    assert track_number("  9 - Title") == 9
    assert track_number("unknown") == 999999
    assert track_number(None) == 999999


def test_load_cache_valid_and_invalid_lines(tmp_path):
    import json
    from id3_analyzer.musicbrainz import load_cache

    cache = tmp_path / "cache.jsonl"
    valid = {"mbid": "release-1", "media": [{"position": 1}]}
    invalid_entries = [
        {"mbid": "release-2"},
        {"media": [{"position": 1}]},
        None,
    ]

    cache.write_text(
        json.dumps(valid) + "\n"
        + "\n".join(json.dumps(item) for item in invalid_entries)
        + "\ninvalid-json\n",
        encoding="utf-8"
    )

    result = load_cache(cache)

    assert result == {"release-1": valid}


def test_load_cache_missing_file(tmp_path):
    from id3_analyzer.musicbrainz import load_cache

    assert load_cache(tmp_path / "missing.jsonl") == {}


def test_fetch_release_success_without_network():
    import json
    from id3_analyzer.musicbrainz import fetch_release

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"id": "release-1"}).encode("utf-8")

    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append((request.full_url, timeout, request.get_header("User-agent")))
        return Response()

    result = fetch_release("release-1", opener, sleeps.append)

    assert result == {"id": "release-1"}
    assert len(calls) == 1
    assert calls[0][1] == 35
    assert "Music metadata normalization" in calls[0][2]
    assert sleeps == []


def test_fetch_release_retries_http_errors():
    import urllib.error
    from id3_analyzer.musicbrainz import fetch_release

    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            request.full_url, 503, "Unavailable", {}, None
        )

    result = fetch_release("release-1", opener, sleeps.append)

    assert result == {"error": "RETRY ESAURITI"}
    assert len(calls) == 5
    assert calls == [35] * 5
    assert sleeps == [3, 6, 9, 12, 15]


def test_fetch_release_non_retryable_http_error():
    import urllib.error
    from id3_analyzer.musicbrainz import fetch_release

    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(timeout)
        raise urllib.error.HTTPError(
            request.full_url, 404, "Not Found", {}, None
        )

    result = fetch_release("release-1", opener, sleeps.append)

    assert result == {"error": "HTTP 404"}
    assert len(calls) == 1
    assert sleeps == []


def test_fetch_release_generic_error_retries():
    from id3_analyzer.musicbrainz import fetch_release

    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(timeout)
        if len(calls) < 5:
            raise OSError("temporary network failure")

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"id":"release-1"}'

        return Response()

    result = fetch_release("release-1", opener, sleeps.append)

    assert result == {"id": "release-1"}
    assert len(calls) == 5
    assert sleeps == [3, 6, 9, 12]


def test_fetch_release_generic_error_exhausted():
    from id3_analyzer.musicbrainz import fetch_release

    calls = []
    sleeps = []

    def opener(request, timeout):
        calls.append(timeout)
        raise OSError("network down")

    result = fetch_release("release-1", opener, sleeps.append)

    assert result == {"error": "network down"}
    assert len(calls) == 5
    assert sleeps == [3, 6, 9, 12]
