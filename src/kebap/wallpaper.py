"""Read and set the desktop background on macOS, Windows and Linux."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

from . import KebapError


def detect_os() -> str:
    """Return 'macos', 'windows' or 'linux'."""
    system = platform.system()
    if system == "Darwin":
        return "macos"
    if system == "Windows":
        return "windows"
    if system == "Linux":
        return "linux"
    raise KebapError(f"Unsupported operating system: {system or 'unknown'}")


def linux_desktop() -> str:
    """Return a normalised desktop environment name, e.g. 'gnome' or 'kde'."""
    raw = (os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "").lower()
    for key, name in (
        ("cinnamon", "cinnamon"),
        ("mate", "mate"),
        ("gnome", "gnome"),
        ("unity", "gnome"),
        ("budgie", "gnome"),
        ("pantheon", "gnome"),
        ("kde", "kde"),
        ("plasma", "kde"),
        ("xfce", "xfce"),
        ("sway", "sway"),
    ):
        if key in raw:
            return name
    return "unknown"


def describe() -> str:
    system = detect_os()
    if system == "linux":
        return f"Linux ({linux_desktop()} desktop)"
    return {"macos": "macOS", "windows": "Windows"}[system]


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except FileNotFoundError as exc:
        raise KebapError(f"Required program not found: {command[0]}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise KebapError(f"{command[0]} failed: {detail}")
    return result.stdout.strip()


# --- macOS -----------------------------------------------------------------

def _macos_get() -> str | None:
    out = _run(["osascript", "-e", 'tell application "System Events" to get picture of current desktop'])
    return out or None


def _macos_set(path: Path) -> None:
    # The path is passed as an argument, never spliced into the script text.
    _run([
        "osascript",
        "-e", "on run argv",
        "-e", 'tell application "System Events" to tell every desktop to set picture to (item 1 of argv)',
        "-e", "end run",
        str(path),
    ])


# --- Windows ---------------------------------------------------------------

_SPI_SETDESKWALLPAPER = 0x0014
_SPI_GETDESKWALLPAPER = 0x0073


def _windows_get() -> str | None:
    import ctypes

    buffer = ctypes.create_unicode_buffer(1024)
    ok = ctypes.windll.user32.SystemParametersInfoW(_SPI_GETDESKWALLPAPER, len(buffer), buffer, 0)
    return buffer.value if ok and buffer.value else None


def _windows_set(path: Path) -> None:
    import ctypes

    # 3 = update the user profile and tell running programs about the change.
    if not ctypes.windll.user32.SystemParametersInfoW(_SPI_SETDESKWALLPAPER, 0, str(path), 3):
        raise KebapError("Windows refused to change the desktop background.")


# --- Linux -----------------------------------------------------------------

_GSETTINGS = {
    "gnome": ("org.gnome.desktop.background", ("picture-uri", "picture-uri-dark"), True),
    "cinnamon": ("org.cinnamon.desktop.background", ("picture-uri",), True),
    "mate": ("org.mate.background", ("picture-filename",), False),
}


def _linux_get() -> str | None:
    desktop = linux_desktop()
    if desktop not in _GSETTINGS:
        return None
    schema, keys, is_uri = _GSETTINGS[desktop]
    value = _run(["gsettings", "get", schema, keys[0]]).strip("'\"")
    if is_uri and value.startswith("file://"):
        from urllib.parse import unquote

        value = unquote(value[len("file://"):])
    return value or None


def _linux_set(path: Path) -> None:
    desktop = linux_desktop()
    if desktop in _GSETTINGS:
        schema, keys, is_uri = _GSETTINGS[desktop]
        value = path.as_uri() if is_uri else str(path)
        for key in keys:
            _run(["gsettings", "set", schema, key, value])
    elif desktop == "kde":
        _run(["plasma-apply-wallpaperimage", str(path)])
    elif desktop == "xfce":
        properties = _run(["xfconf-query", "-c", "xfce4-desktop", "-l"]).splitlines()
        targets = [p for p in properties if p.endswith("/last-image")]
        if not targets:
            raise KebapError("Found no XFCE background setting to change.")
        for prop in targets:
            _run(["xfconf-query", "-c", "xfce4-desktop", "-p", prop, "-s", str(path)])
    elif desktop == "sway":
        _run(["swaymsg", "output", "*", "bg", str(path), "fill"])
    elif shutil.which("feh"):
        _run(["feh", "--bg-fill", str(path)])
    else:
        raise KebapError(
            "Don't know how to set the background on this desktop. "
            "Supported: GNOME, Cinnamon, MATE, KDE Plasma, XFCE, sway, or anything with feh installed."
        )


# --- Public API ------------------------------------------------------------

def get_current() -> str | None:
    """Return the current background's path, or None if it can't be read."""
    getter = {"macos": _macos_get, "windows": _windows_get, "linux": _linux_get}[detect_os()]
    try:
        return getter()
    except (KebapError, OSError):
        return None


def set_wallpaper(path: Path) -> None:
    path = path.resolve()
    if not path.is_file():
        raise KebapError(f"Picture not found: {path}")
    {"macos": _macos_set, "windows": _windows_set, "linux": _linux_set}[detect_os()](path)
