"""Find and download a random kebap picture from Wikimedia Commons."""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from . import KebapError, __version__

API_URL = "https://commons.wikimedia.org/w/api.php"
TIMEOUT = 30

# Wikimedia throttles clients that don't identify themselves, so say what this
# is. Set KEBAP_CONTACT (a URL or email) to add a way to reach you; Wikimedia's
# policy asks for one and gives identified clients more headroom.
CONTACT_ENV = "KEBAP_CONTACT"

# Retry on rate limiting or a temporarily unavailable server.
RETRY_STATUS = frozenset({429, 503})
MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 30

# Search results are reused for a day, so most runs make no API call at all.
CACHE_MAX_AGE_SECONDS = 24 * 60 * 60

# Images are only ever downloaded from these hosts, over HTTPS.
ALLOWED_IMAGE_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_MIME = frozenset({"image/jpeg", "image/png"})
# Only JPEGs are picked: Wikimedia keeps PNG thumbnails as PNG, and a
# wallpaper-sized PNG photo easily exceeds the download cap.
SEARCH_MIME = frozenset({"image/jpeg"})

# Wallpaper-sized, landscape pictures only.
MIN_WIDTH = 1600
TARGET_WIDTH = 3840

# Tried in order until one yields a usable picture. The first asks for files
# tagged as depicting a kebab dish (doner, kebab, shish, Adana, Iskender); the
# second is a plain title search in case the first comes back empty.
SEARCHES = (
    "filetype:bitmap haswbstatement:"
    "P180=Q20734|P180=Q179010|P180=Q20655532|P180=Q352253|P180=Q344066",
    "filetype:bitmap intitle:kebab",
)


@dataclass(frozen=True)
class Candidate:
    title: str
    download_url: str
    page_url: str
    license: str


def _require_allowed(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_IMAGE_HOSTS:
        raise KebapError(f"Refusing to download from an unexpected address: {url}")


class _AllowlistRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only if it stays on an allowed image host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _require_allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class RateLimited(KebapError):
    """Wikimedia kept answering 'too many requests' after all retries."""


def user_agent() -> str:
    contact = os.environ.get(CONTACT_ENV, "").strip()
    detail = f"desktop wallpaper tool; {contact}" if contact else "desktop wallpaper tool"
    return f"kebap/{__version__} ({detail}) python-urllib"


def _retry_delay(exc: urllib.error.HTTPError, attempt: int) -> float:
    """Seconds to wait: the server's Retry-After if sane, else exponential backoff."""
    header = exc.headers.get("Retry-After") if exc.headers else None
    if header and header.strip().isdigit():
        return min(float(header.strip()), MAX_WAIT_SECONDS)
    return min(2 ** attempt + random.uniform(0, 1), MAX_WAIT_SECONDS)


def _open(url: str, opener=None, *, sleep=time.sleep):
    request = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    host = urllib.parse.urlsplit(url).hostname
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if opener is not None:
                return opener.open(request, timeout=TIMEOUT)
            return urllib.request.urlopen(request, timeout=TIMEOUT)
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUS:
                raise KebapError(f"Request failed with HTTP {exc.code}: {url}") from exc
            if attempt == MAX_ATTEMPTS:
                raise RateLimited(
                    f"{host} is rate limiting requests (HTTP {exc.code}) and still was after "
                    f"{MAX_ATTEMPTS} tries. Wait a few minutes and run kebap again."
                ) from exc
            delay = _retry_delay(exc, attempt)
            print(f"  ..  {host} says too many requests, retrying in {delay:.0f}s", flush=True)
            sleep(delay)
        except urllib.error.URLError as exc:
            raise KebapError(f"Could not reach {host}: {exc.reason}") from exc
    raise AssertionError("unreachable")


def _search(query: str) -> list[Candidate]:
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": "6",
        "gsrlimit": "50",
        "gsrsort": "random",
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiextmetadatafilter": "LicenseShortName",
        "iiurlwidth": str(TARGET_WIDTH),
    }
    with _open(f"{API_URL}?{urllib.parse.urlencode(params)}") as response:
        try:
            data = json.load(response)
        except ValueError as exc:
            raise KebapError("Wikimedia returned an unreadable answer.") from exc
    if "error" in data:
        raise KebapError(f"Wikimedia search failed: {data['error'].get('info', 'unknown error')}")

    candidates = []
    for page in data.get("query", {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        width, height = info.get("width", 0), info.get("height", 0)
        if info.get("mime") not in SEARCH_MIME or width < MIN_WIDTH or width <= height:
            continue
        url = info.get("thumburl") or info.get("url")
        if not url:
            continue
        license_name = info.get("extmetadata", {}).get("LicenseShortName", {}).get("value", "unknown")
        candidates.append(
            Candidate(
                title=page.get("title", "").removeprefix("File:"),
                download_url=url,
                page_url=info.get("descriptionurl", ""),
                license=license_name,
            )
        )
    return candidates


def _search_all() -> list[Candidate]:
    for query in SEARCHES:
        candidates = _search(query)
        if candidates:
            return candidates
    return []


def _load_cache(path: Path) -> tuple[list[Candidate], float]:
    """Return (candidates, age in seconds); empty list if missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        candidates = [Candidate(**item) for item in data["candidates"]]
        return candidates, time.time() - float(data["saved_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return [], float("inf")


def _save_cache(path: Path, candidates: list[Candidate]) -> None:
    payload = {"saved_at": time.time(), "candidates": [asdict(c) for c in candidates]}
    try:
        path.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        pass  # caching is an optimisation; never fail a run over it


def pick_random(cache_path: Path | None = None) -> Candidate:
    """Return one random wallpaper-sized kebap picture.

    With ``cache_path``, search results are reused for a day, and an older cache
    is used as a fallback if Wikimedia is rate limiting.
    """
    cached, age = _load_cache(cache_path) if cache_path else ([], float("inf"))
    if cached and age < CACHE_MAX_AGE_SECONDS:
        return random.choice(cached)

    try:
        candidates = _search_all()
    except RateLimited:
        if cached:
            print("  ..  using yesterday's search results instead", flush=True)
            return random.choice(cached)
        raise

    if not candidates:
        raise KebapError("Found no suitable kebap picture. The world is a darker place.")
    if cache_path:
        _save_cache(cache_path, candidates)
    return random.choice(candidates)


def download(candidate: Candidate, destination: Path) -> Path:
    """Download the picture to ``destination``, enforcing host and size limits."""
    _require_allowed(candidate.download_url)
    opener = urllib.request.build_opener(_AllowlistRedirects)
    with _open(candidate.download_url, opener) as response:
        _require_allowed(response.geturl())
        mime = response.headers.get_content_type()
        if mime not in ALLOWED_MIME:
            raise KebapError(f"Server sent {mime}, not a JPEG or PNG.")
        total = 0
        with open(destination, "wb") as out:
            while chunk := response.read(64 * 1024):
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    out.close()
                    destination.unlink(missing_ok=True)
                    raise KebapError("Picture is larger than the 20 MB limit.")
                out.write(chunk)
    return destination
