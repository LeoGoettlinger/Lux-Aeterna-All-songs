# Lux-aeterna music downloader

This is **not my music**; the artist is [Lux-aeterna](https://pixabay.com/users/lux-aeterna-49389944/?tab=music). The script uses Pixabay's own download button to collect the artist's music for personal use. Check the [Pixabay Content License](https://pixabay.com/service/license-summary/) and individual track information before using or redistributing any music; some tracks are registered with Content ID.

## Setup and run

You need Python 3.9 or newer, an internet connection, a graphical desktop, and space for the tracks plus a second copy in the playlist folders. Download or clone this repository, open a terminal **in the repository folder**, then run:

**Windows (PowerShell):**

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python scripts\download_music.py
```

**macOS / Linux:**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/download_music.py
```

A Chromium window opens. Sign in or complete any verification yourself if Pixabay requests it. Keep the browser open. If a track does not start downloading automatically, click Pixabay's download button in the browser within 60 seconds. Stop with Ctrl+C; run the same command again to resume and retry failures. If verification or the page layout prevents discovery, resolve it in the browser and restart.

The `music/All Tracks/` folder holds the tracks; `music/Playlists/` has copies organized into approximate themes inferred from titles and visible tags, not official artist playlists. `music/manifest.csv` records source links, results, and errors. These folders are local and ignored by Git. Use `--output PATH` to choose another location, or `--manual-wait 120` to allow more time for manual downloads.

The browser profile is stored in `~/.lux-aeterna-browser` to retain your login between runs. It may contain sensitive session cookies; do not share it. Run `python scripts/download_music.py --help` using the virtual-environment Python for other options.

**Limitations:** This has not been tested against live downloads from this environment: Pixabay blocked the GitHub-hosted runner and the sandbox cannot connect directly. Pixabay can change its site or require account verification. The program reports failed downloads in the manifest rather than claiming success; it does not bypass those restrictions. The number of tracks may change, so compare the discovered count against the artist's profile.
