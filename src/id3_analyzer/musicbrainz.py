"""Utilities for MusicBrainz text normalization and HTTP retries."""

import re
import unicodedata
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


def norm(value):
    """Normalize text for MusicBrainz matching."""
    if value is None:
        value = ""
    value = str(value)
    value = unicodedata.normalize("NFKD", value)
    value = "".join(
        char for char in value
        if not unicodedata.combining(char)
    )
    value = value.casefold()
    return " ".join(value.split())


def norm_match(value):
    """Exact compatibility with historical musicbrainz_match.norm."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def norm_tracks(value):
    """Exact compatibility with historical compare_musicbrainz_tracks.norm."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.casefold()
    value = re.sub(r"['’‘ʼ`´]", "", value)
    value = value.replace("‐", "-").replace("‑", "-")
    value = value.replace("–", "-").replace("—", "-")
    value = value.encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def lucene(value):
    """Exact compatibility with historical MusicBrainz Lucene escaping."""
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


def retry_delay(error, attempt, now=None):
    """Calculate retry delay with historical MusicBrainz semantics."""
    value = error.headers.get("Retry-After") if hasattr(error, "headers") else None

    if value:
        try:
            return min(120, max(2, int(value)))
        except Exception:
            try:
                current = now or datetime.now().astimezone()
                retry_time = parsedate_to_datetime(value)
                if current.tzinfo is None:
                    current = current.astimezone()
                if retry_time.tzinfo is None:
                    retry_time = retry_time.replace(tzinfo=current.tzinfo)
                delay = (retry_time - current).total_seconds()
                return min(120, max(2, int(delay)))
            except Exception:
                pass

    return min(60, 2 ** attempt)


# Compatibility functions extracted from compare_musicbrainz_tracks.py

def local_key(artist, album):
    """Build the historical normalized artist/album key."""
    return norm_tracks(artist), norm_tracks(album)


def release_tracks(data):
    """Extract (disc, normalized title, original title) tuples."""
    result = []
    for medium in data.get("media", []):
        disc = str(medium.get("position", ""))
        for track in medium.get("tracks", []):
            title = track.get("title") or track.get(
                "recording", {}
            ).get("title", "")
            result.append((disc, norm_tracks(title), title))
    return result


def similarity(local, remote):
    """Calculate historical sequence similarity and title coverage."""
    from collections import Counter
    from difflib import SequenceMatcher

    a = [x[1] for x in local if x[1]]
    b = [x[1] for x in remote if x[1]]
    if not a or not b:
        return 0, 0, 0, 0

    exact = sum((Counter(a) & Counter(b)).values())
    coverage = exact / len(a) * 100
    precision = exact / len(b) * 100
    ratio = SequenceMatcher(None, a, b, autojunk=False).ratio() * 100

    return round(ratio, 1), round(coverage, 1), exact, round(precision, 1)


def compare_disc(local, remote):
    """Compare two discs and return missing and extra normalized titles."""
    from collections import Counter

    ratio, coverage, exact, precision = similarity(local, remote)
    missing = []
    extra = []

    local_counts = Counter(x[1] for x in local if x[1])
    remote_counts = Counter(x[1] for x in remote if x[1])

    for title, count in (local_counts - remote_counts).items():
        missing.extend([title] * count)
    for title, count in (remote_counts - local_counts).items():
        extra.extend([title] * count)

    return ratio, coverage, exact, precision, missing, extra


def path_disc(path, fallback=""):
    """Detect disc number from directory, fallback, or track filename."""
    import re

    parts = str(path).replace("\\", "/").split("/")
    for part in reversed(parts):
        match = re.search(r"(?:cd|disc|disk)[ ._-]*0*(\d+)", part, re.I)
        if match:
            return str(int(match.group(1)))

    match = re.match(r"\s*(\d+)\s*/", str(fallback))
    if match:
        return str(int(match.group(1)))

    filename = parts[-1] if parts else ""
    match = re.match(r".*?\s-\s([1-9])\d{2}\s-", filename)
    if match:
        return str(int(match.group(1)))

    return str(fallback or "")


def track_number(value):
    """Extract the leading track number, preserving historical fallback."""
    import re

    match = re.match(r"\s*(\d+)", str(value or ""))
    return int(match.group(1)) if match else 999999


def load_cache(cache_path):
    """Load valid MusicBrainz releases from a JSONL cache file."""
    import json
    import os

    result = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                    if item.get("mbid") and item.get("media"):
                        result[item["mbid"]] = item
                except Exception:
                    continue
    return result


def fetch_release(mbid, opener=None, sleeper=None):
    """Fetch a MusicBrainz release, preserving historical retry semantics."""
    import json
    import time
    import urllib.request
    import urllib.error

    if opener is None:
        opener = urllib.request.urlopen
    if sleeper is None:
        sleeper = time.sleep

    url = (
        "https://musicbrainz.org/ws/2/release/"
        + str(mbid)
        + "?inc=recordings&fmt=json"
    )
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent":
            "ID3-Library-Analyzer/1.2 (Music metadata normalization)"
        },
    )

    for attempt in range(5):
        try:
            with opener(request, timeout=35) as response:
                return json.loads(response.read().decode("utf-8"))

        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504):
                return {"error": "HTTP " + str(error.code)}

            delay = min(60, 3 * (attempt + 1))
            print(
                "RETRY", mbid, error.code, delay, "SEC",
                flush=True
            )
            sleeper(delay)

        except Exception as error:
            if attempt == 4:
                return {"error": str(error)}
            sleeper(3 * (attempt + 1))

    return {"error": "RETRY ESAURITI"}
