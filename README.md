# kebap

Sets a random picture of a kebap as your desktop background, after checking it.

## Install

```bash
pipx install .
```

or `uv tool install .`

## Use

```bash
kebap              # fetch, check, set as background
kebap --dry-run    # fetch and check, leave the background alone
kebap --restore    # put back the background you had before
kebap --no-scan    # skip the antivirus scan and VirusTotal lookup
```

## What it does

1. Detects the operating system (macOS, Windows, or Linux plus desktop environment).
2. Picks a random wallpaper-sized kebap picture from Wikimedia Commons.
3. Checks it:
   - downloaded over HTTPS from Wikimedia's image hosts only, 20 MB cap
   - file signature must be a real JPEG or PNG
   - scanned with ClamAV or Windows Defender, if installed
   - hash looked up on VirusTotal, if `KEBAP_VT_API_KEY` is set (only the hash is sent)
   - decoded and re-encoded to a fresh JPEG; only that copy is ever used
4. Sets it as the background and prints the picture's credit and licence.

No check can prove a file is malware-free. The re-encode step is the strongest
one: the wallpaper is a file kebap wrote itself from pixels, not the downloaded bytes.

## Rate limits

Wikimedia throttles busy or anonymous clients. kebap keeps its requests low:

- search results are cached for a day in kebap's data folder, so most runs only
  download one picture and make no search request
- on "too many requests" it waits (honouring `Retry-After`, up to 30 s) and
  retries up to 4 times, then falls back to an older cache if it has one
- set `KEBAP_CONTACT` to a URL or email to include it in the User-Agent, as
  Wikimedia's policy asks; identified clients get more headroom

Exit codes: `0` success, `1` error, `2` a check failed and the picture was discarded.

## Supported desktops

macOS, Windows, and on Linux: GNOME (and Unity, Budgie, Pantheon), Cinnamon,
MATE, KDE Plasma, XFCE, sway, or any desktop with `feh` installed.

On macOS the first run asks for permission to control System Events.

## Tests

```bash
python -m unittest discover tests
```
