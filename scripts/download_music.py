#!/usr/bin/env python3
"""Download Lux-aeterna's public Pixabay music into an Actions artifact."""
import concurrent.futures
import csv
import html
import json
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urljoin, unquote, urlparse

import requests
from bs4 import BeautifulSoup

BASE = 'https://pixabay.com'
PROFILE = BASE + '/users/lux-aeterna-49389944/?tab=music&order=latest&pagi={}'
ROOT = Path('music')
ALL = ROOT / 'All Tracks'
ALL.mkdir(parents=True, exist_ok=True)
session = requests.Session()
session.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'})

def get(url):
    for attempt in range(3):
        try:
            r = session.get(url, timeout=45)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)

def safe(value):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', value).strip(' .')[:140] or 'Untitled'

def collect():
    tracks = {}
    for page in range(1, 51):
        r = get(PROFILE.format(page))
        soup = BeautifulSoup(r.text, 'html.parser')
        found = 0
        for a in soup.select('a[href]'):
            href = a.get('href', '')
            match = re.search(r'/music/(?!search/)[^/?#]+-(\d+)/', href)
            title = a.get_text(' ', strip=True)
            if not match or not title or match.group(1) in tracks:
                continue
            parent = a
            for _ in range(5):
                if parent.parent:
                    parent = parent.parent
            tracks[match.group(1)] = {'id': match.group(1), 'title': title, 'url': urljoin(BASE, href), 'context': parent.get_text(' ', strip=True)}
            found += 1
        print(f'Profile page {page}: {found} new tracks', flush=True)
        if not found:
            break
        # The last page has no next-page link.
        if not soup.find('a', href=re.compile(r'[?&]pagi=' + str(page + 1) + r'(?:&|$)')):
            break
    return list(tracks.values())

def category(track):
    text = (track['title'] + ' ' + unquote(track['url']) + ' ' + track['context']).lower()
    if any(x in text for x in ('horror', 'dark', 'creepy', 'scary', 'liminal', 'backroom')):
        return 'Dark and Liminal'
    if any(x in text for x in ('sleep', 'meditat', 'relax', 'peace', 'dream', 'calm')):
        return 'Calm and Dreamy'
    if any(x in text for x in ('winter', 'snow', 'frost', 'nature', 'forest', 'rain')):
        return 'Nature and Winter'
    return 'Other Ambient'

def download(track):
    try:
        page = get(track['url']).text
        # URLs may be HTML/JSON escaped in Pixabay's embedded page data.
        raw = html.unescape(page).replace('\\/', '/').replace('\\u002F', '/').replace('\\u0026', '&')
        urls = re.findall(r'https?://[^\s"\'<>\\]+?\.mp3(?:\?[^\s"\'<>\\]*)?', raw, flags=re.I)
        urls = list(dict.fromkeys(urls))
        if not urls:
            raise ValueError('No MP3 URL found on track page')
        # Prefer the original downloadable file over preview variants.
        urls.sort(key=lambda u: ('download/audio/' not in u, 'preview' in u))
        data = get(urls[0]).content
        if len(data) < 10000 or data.lstrip().startswith((b'<!DOCTYPE', b'<html')):
            raise ValueError('Response does not appear to be an audio file')
        filename = safe(track['title']) + ' [' + track['id'] + '].mp3'
        (ALL / filename).write_bytes(data)
        folder = ROOT / 'Playlists' / category(track)
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ALL / filename, folder / filename)
        track['playlist'] = folder.name
        track['status'] = 'downloaded'
    except Exception as exc:
        track['status'] = 'FAILED: ' + str(exc)
        print(f"Failed {track['id']} {track['title']}: {exc}", flush=True)
    return track

def main():
    tracks = collect()
    if not tracks:
        raise SystemExit('No tracks found; Pixabay may have blocked the request or changed its page layout.')
    print(f'Found {len(tracks)} tracks; downloading', flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(download, tracks))
    with (ROOT / 'manifest.csv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['id', 'title', 'url', 'playlist', 'status'], extrasaction='ignore')
        writer.writeheader()
        writer.writerows(results)
    failures = sum(t['status'] != 'downloaded' for t in results)
    print(f'Downloaded {len(results)-failures}/{len(results)} tracks; {failures} failed.', flush=True)
    if failures:
        raise SystemExit(1)

if __name__ == '__main__':
    main()
