"""Safety checks for a downloaded picture.

No check can prove a file is harmless. These are layered so that the file
finally used as wallpaper is one this program wrote itself from decoded pixels,
never the bytes that came off the network.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import warnings
from pathlib import Path

from PIL import Image

from . import CheckFailed

MAGIC = {
    b"\xff\xd8\xff": "JPEG",
    b"\x89PNG\r\n\x1a\n": "PNG",
}
MAX_PIXELS = 120_000_000
VT_ENV = "KEBAP_VT_API_KEY"


def check_magic(path: Path) -> str:
    """Confirm the file really starts like a JPEG or PNG. Returns the format."""
    with open(path, "rb") as handle:
        head = handle.read(16)
    for signature, name in MAGIC.items():
        if head.startswith(signature):
            return name
    raise CheckFailed("File is not a real JPEG or PNG (wrong file signature).")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _defender_path() -> str | None:
    if os.name != "nt":
        return None
    candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
    return str(candidate) if candidate.exists() else None


def antivirus_scan(path: Path) -> str | None:
    """Scan with ClamAV or Windows Defender if present.

    Returns the scanner's name, or None when no scanner is installed.
    """
    clam = shutil.which("clamdscan") or shutil.which("clamscan")
    if clam:
        result = subprocess.run([clam, "--no-summary", str(path)], capture_output=True, text=True, timeout=300)
        if result.returncode == 1:
            raise CheckFailed(f"ClamAV flagged the file: {result.stdout.strip()}")
        if result.returncode != 0:
            raise CheckFailed(f"ClamAV could not scan the file: {(result.stderr or result.stdout).strip()}")
        return "ClamAV"

    defender = _defender_path()
    if defender:
        result = subprocess.run(
            [defender, "-Scan", "-ScanType", "3", "-File", str(path), "-DisableRemediation"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.returncode == 2:
            raise CheckFailed("Windows Defender flagged the file.")
        if result.returncode != 0:
            raise CheckFailed("Windows Defender could not scan the file.")
        return "Windows Defender"

    return None


def virustotal_lookup(file_hash: str) -> str | None:
    """Look the hash up on VirusTotal if an API key is configured.

    Only the hash is sent, never the file. Returns a short verdict, or None when
    no key is set.
    """
    api_key = os.environ.get(VT_ENV)
    if not api_key:
        return None
    request = urllib.request.Request(
        f"https://www.virustotal.com/api/v3/files/{file_hash}",
        headers={"x-apikey": api_key, "accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            stats = json.load(response)["data"]["attributes"]["last_analysis_stats"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return "not known to VirusTotal"
        return f"lookup skipped (HTTP {exc.code})"
    except (urllib.error.URLError, KeyError, ValueError):
        return "lookup skipped (no usable answer)"
    flagged = stats.get("malicious", 0) + stats.get("suspicious", 0)
    if flagged:
        raise CheckFailed(f"VirusTotal: {flagged} engines flag this file.")
    return "clean on VirusTotal"


def reencode(source: Path, destination: Path) -> Path:
    """Decode the picture fully and write its pixels to a fresh JPEG.

    This drops metadata, embedded profiles and anything appended to or hidden in
    the original file. A file that does not decode cleanly is rejected.
    """
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source, formats=("JPEG", "PNG")) as image:
                image.verify()
            # verify() leaves the image unusable, so open it again to decode.
            with Image.open(source, formats=("JPEG", "PNG")) as image:
                image.load()
                clean = Image.new("RGB", image.size)
                clean.paste(image.convert("RGB"))
    except CheckFailed:
        raise
    except Exception as exc:  # Pillow raises many types for corrupt input
        raise CheckFailed(f"Picture did not decode cleanly: {exc}") from exc
    clean.save(destination, format="JPEG", quality=92)
    return destination
