"""Command line entry point for kebap."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

from . import CheckFailed, KebapError, __version__, check, fetch, wallpaper

KEEP_PICTURES = 5


def data_dir() -> Path:
    system = wallpaper.detect_os()
    if system == "macos":
        base = Path.home() / "Library" / "Application Support"
    elif system == "windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = base / "kebap"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _state_file() -> Path:
    return data_dir() / "state.json"


def _say(message: str) -> None:
    print(message, flush=True)


def _remember_previous() -> None:
    """Save the pre-kebap background once, so --restore can bring it back."""
    current = wallpaper.get_current()
    if not current:
        return
    try:
        if Path(current).resolve().parent == data_dir().resolve():
            return  # already a kebap; keep the older, real original
    except OSError:
        pass
    _state_file().write_text(json.dumps({"previous": current}), encoding="utf-8")


def _prune(directory: Path) -> None:
    pictures = sorted(directory.glob("kebap-*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in pictures[KEEP_PICTURES:]:
        old.unlink(missing_ok=True)


def restore() -> int:
    try:
        previous = json.loads(_state_file().read_text(encoding="utf-8"))["previous"]
    except (OSError, ValueError, KeyError):
        raise KebapError("No previous background saved, so there is nothing to restore.")
    wallpaper.set_wallpaper(Path(previous))
    _say(f"Restored your previous background: {previous}")
    return 0


def run(dry_run: bool, scan: bool) -> int:
    _say(f"Detected {wallpaper.describe()}.")

    candidate = fetch.pick_random(cache_path=data_dir() / "search-cache.json")
    _say(f"Picked: {candidate.title}")

    workdir = Path(tempfile.mkdtemp(prefix="kebap-"))
    try:
        raw = fetch.download(candidate, workdir / "download.bin")
        _say(f"Downloaded {raw.stat().st_size / 1024:.0f} KB from Wikimedia Commons.")

        kind = check.check_magic(raw)
        _say(f"  ok  file signature is {kind}")

        if scan:
            scanner = check.antivirus_scan(raw)
            _say(f"  ok  {scanner} scan clean" if scanner else "  --  no antivirus scanner installed, skipped")
            verdict = check.virustotal_lookup(check.sha256(raw))
            _say(f"  ok  {verdict}" if verdict else f"  --  VirusTotal lookup skipped ({check.VT_ENV} not set)")
        else:
            _say("  --  antivirus scan and VirusTotal lookup skipped (--no-scan)")

        clean = check.reencode(raw, workdir / "clean.jpg")
        _say("  ok  decoded and re-encoded as a fresh JPEG")

        if dry_run:
            _say("Dry run: all checks passed, background left unchanged.")
            return 0

        final = data_dir() / f"kebap-{time.strftime('%Y%m%d-%H%M%S')}.jpg"
        shutil.move(str(clean), final)
        _remember_previous()
        wallpaper.set_wallpaper(final)
        _prune(final.parent)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    _say("Background set. Guten Appetit!")
    _say(f"Credit: {candidate.title} ({candidate.license}) {candidate.page_url}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kebap",
        description="Download a random picture of a kebap, check it, and set it as your desktop background.",
    )
    parser.add_argument("--dry-run", action="store_true", help="download and check, but leave the background alone")
    parser.add_argument("--restore", action="store_true", help="put back the background you had before kebap")
    parser.add_argument("--no-scan", action="store_true", help="skip the antivirus scan and VirusTotal lookup")
    parser.add_argument("--version", action="version", version=f"kebap {__version__}")
    args = parser.parse_args(argv)

    try:
        if args.restore:
            return restore()
        return run(dry_run=args.dry_run, scan=not args.no_scan)
    except CheckFailed as exc:
        print(f"kebap: check failed, picture discarded: {exc}", file=sys.stderr)
        return 2
    except KebapError as exc:
        print(f"kebap: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
