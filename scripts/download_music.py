#!/usr/bin/env python3
"""Download Lux-aeterna's Pixabay tracks using the site's own download button.

A visible browser is intentional: the user can sign in or complete any site
verification. No cookies, credentials or verification challenges are bypassed.
"""
import argparse
import csv
import re
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.sync_api import Error as PlaywrightError, sync_playwright

BASE = 'https://pixabay.com'
PROFILE = BASE + '/users/lux-aeterna-49389944/?tab=music&order=latest&pagi={}'
TRACK_RE = re.compile(r'^/(?:[a-z]{2}/)?music/(?!search/)[^/]+-(\d+)/?$')
FIELDS = ['id', 'title', 'url', 'playlist', 'filename', 'status', 'error']


def safe_name(text, limit=100):
    text = unicodedata.normalize('NFC', text)
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', text).strip(' .')
    if not text:
        text = 'Untitled'
    # Windows reserves these names even when they have an extension.
    if re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', text, re.I):
        text = '_' + text
    return text[:limit].rstrip(' .') or 'Untitled'


def classify(text):
    text = text.lower()
    if any(word in text for word in ('dark', 'horror', 'scary', 'creepy', 'liminal', 'backroom', 'dread', 'void')):
        return 'Dark and Liminal'
    if any(word in text for word in ('sleep', 'meditat', 'relax', 'peace', 'dream', 'calm', 'seren')):
        return 'Calm and Dreamy'
    if any(word in text for word in ('winter', 'snow', 'frost', 'nature', 'forest', 'rain', 'ocean')):
        return 'Nature and Winter'
    return 'Other Ambient'


def pause(message):
    print('\n' + message, flush=True)
    try:
        input('Press Enter to continue (or Ctrl+C to stop): ')
    except EOFError:
        raise RuntimeError('Interactive terminal required. Run this script in a terminal.')


def goto(page, url):
    try:
        response = page.goto(url, wait_until='domcontentloaded', timeout=60000)
        page.wait_for_timeout(1500)
    except PlaywrightError as exc:
        print('Page load issue:', exc)
        response = None
    if response and response.status >= 400:
        print(f'Pixabay returned HTTP {response.status}.')
    # Avoid retrying challenges automatically; the person controls the browser.
    for _ in range(3):
        title = page.title().lower()
        text = page.locator('body').inner_text(timeout=10000)[:2000].lower() if page.locator('body').count() else ''
        if (response and response.status in (403, 429)) or any(x in title + ' ' + text for x in ('verify you are human', 'checking your browser', 'just a moment', 'security check')):
            pause('If Pixabay asks for verification or sign-in, complete it in the browser. If needed, reload the page.')
            response = None
            page.wait_for_timeout(1000)
        else:
            break


def discover(page):
    tracks = {}
    for number in range(1, 101):
        print(f'Checking profile page {number}...', flush=True)
        goto(page, PROFILE.format(number))
        # Trigger lazy-loaded entries without depending on a fixed page size.
        page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
        page.wait_for_timeout(1000)
        entries = page.locator('a[href*="/music/"]').evaluate_all('''els => els.map(a => {
          let p = a;
          for (let i = 0; i < 4 && p.parentElement; i++) p = p.parentElement;
          return {href: a.href, title: (a.innerText || a.textContent || '').trim(),
                  context: (p.innerText || '').slice(0, 1500)};
        })''')
        found = 0
        for item in entries:
            parsed = urlparse(item['href'])
            if parsed.hostname not in ('pixabay.com', 'www.pixabay.com'):
                continue
            match = TRACK_RE.match(parsed.path)
            title = ' '.join(item['title'].split())
            if not match or not title or match.group(1) in tracks:
                continue
            tracks[match.group(1)] = {'id': match.group(1), 'title': title,
                'url': urljoin(BASE, parsed.path), 'context': item['context']}
            found += 1
        print(f'  {found} new tracks; {len(tracks)} total.', flush=True)
        if not found:
            if number == 1:
                raise RuntimeError('No tracks found. Check the browser for a sign-in, verification or page error, then restart.')
            break
        # Look for the next page by URL, independent of translated labels.
        links = page.locator('a[href]').evaluate_all('els => els.map(a => a.href)')
        has_next = any(urlparse(link).hostname in ('pixabay.com', 'www.pixabay.com')
                       and '/users/' in urlparse(link).path
                       and parse_qs(urlparse(link).query).get('pagi') == [str(number + 1)]
                       for link in links)
        if not has_next:
            break
    return list(tracks.values())


def load_manifest(path):
    if not path.exists():
        return {}
    with path.open(encoding='utf-8-sig', newline='') as f:
        return {row['id']: row for row in csv.DictReader(f) if row.get('id')}


def write_manifest(path, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def wait_for_download(page, downloads, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not downloads:
        page.wait_for_timeout(250)
    return bool(downloads)


def click_download(page):
    # Only click the site's actual download control, never a random MP3 URL.
    selectors = [
        'button:has-text("Free download")', 'a:has-text("Free download")',
        'button:has-text("Kostenloser Download")', 'a:has-text("Kostenloser Download")',
        '[data-testid="download-button"]', 'button[aria-label*="Download" i]',
        'a[aria-label*="Download" i]',
    ]
    for selector in selectors:
        loc = page.locator(selector)
        for index in range(min(loc.count(), 10)):
            candidate = loc.nth(index)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    candidate.click(timeout=5000)
                    return True
            except PlaywrightError:
                continue
    return False


def fetch_track(context, track, target, manual_wait):
    page = context.new_page()
    downloads = []
    # Downloads can originate from a popup, so subscribe on the context's pages.
    def listen(p):
        p.on('download', lambda download: downloads.append(download))
    context.on('page', listen)
    listen(page)
    try:
        goto(page, track['url'])
        clicked = click_download(page)
        if clicked:
            wait_for_download(page, downloads, 12)
        if not downloads:
            print('  Automatic download did not start. Use the Pixabay download button in the browser.')
            print(f'  Waiting up to {manual_wait} seconds; complete any sign-in or verification if requested.', flush=True)
            wait_for_download(page, downloads, manual_wait)
        if not downloads:
            raise RuntimeError('No download received. Check sign-in/verification or retry this track.')
        download = downloads[0]
        # Use a temporary path so interrupted downloads cannot be mistaken for complete tracks.
        temp = target.with_suffix('.part')
        try:
            download.save_as(str(temp))
            failure = download.failure()
            if failure:
                raise RuntimeError('Browser download failed: ' + failure)
            if not temp.exists() or temp.stat().st_size < 10000:
                raise RuntimeError('Downloaded file is missing or unexpectedly small')
            # MP3: ID3 metadata or an MPEG audio frame; reject HTML/error pages.
            with temp.open('rb') as f:
                head = f.read(3)
            if not (head == b'ID3' or (len(head) >= 2 and head[0] == 0xff and head[1] & 0xe0 == 0xe0)):
                raise RuntimeError('Downloaded file does not look like an MP3')
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    finally:
        context.remove_listener('page', listen)
        page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('music'), help='Output folder (default: music)')
    parser.add_argument('--manual-wait', type=int, default=60, help='Seconds to wait for a manual download (default: 60)')
    parser.add_argument('--profile', type=Path, default=Path.home() / '.lux-aeterna-browser', help='Browser profile directory for Pixabay sign-in')
    args = parser.parse_args()
    if args.manual_wait < 0:
        parser.error('--manual-wait must be nonnegative')
    root = args.output.resolve()
    all_dir = root / 'All Tracks'
    all_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = root / 'manifest.csv'
    previous = load_manifest(manifest_path)
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(str(args.profile.expanduser().resolve()), headless=False,
                                                        accept_downloads=True, locale='en-US')
        try:
            page = context.pages[0] if context.pages else context.new_page()
            print('A browser will open. If Pixabay asks you to sign in or verify, do so there.')
            tracks = discover(page)
            print(f'Found {len(tracks)} tracks. Categories are approximate, based on titles and visible tags.')
            rows = []
            for i, track in enumerate(tracks, 1):
                category = classify(track['title'] + ' ' + track['context'] + ' ' + track['url'])
                filename = safe_name(track['title']) + ' [' + track['id'] + '].mp3'
                target = all_dir / filename
                row = dict(track, playlist=category, filename=filename, status='', error='')
                # Reuse only files produced by a previously successful manifest entry.
                old = previous.get(track['id'], {})
                oldpath = all_dir / Path(old.get('filename', '')).name
                if old.get('status') == 'downloaded' and oldpath.is_file() and oldpath.stat().st_size >= 10000:
                    if oldpath != target and not target.exists():
                        oldpath.rename(target)
                    row['status'] = 'downloaded'
                    print(f'[{i}/{len(tracks)}] Already downloaded: {track["title"]}')
                else:
                    print(f'[{i}/{len(tracks)}] Downloading: {track["title"]}', flush=True)
                    try:
                        fetch_track(context, track, target, args.manual_wait)
                        row['status'] = 'downloaded'
                    except (Exception, KeyboardInterrupt) as exc:
                        row['status'] = 'failed'
                        row['error'] = str(exc) or type(exc).__name__
                        print('  Failed:', row['error'], flush=True)
                        if isinstance(exc, KeyboardInterrupt):
                            rows.append(row)
                            write_manifest(manifest_path, rows + [previous[t['id']] for t in tracks[i:] if t['id'] in previous])
                            raise
                if row['status'] == 'downloaded':
                    folder = root / 'Playlists' / category
                    folder.mkdir(parents=True, exist_ok=True)
                    if not (folder / filename).exists():
                        shutil.copy2(target, folder / filename)
                rows.append(row)
                # Keep progress for remaining previous entries too, for interrupted runs.
                write_manifest(manifest_path, rows + [previous[t['id']] for t in tracks[i:] if t['id'] in previous])
            failed = sum(r['status'] != 'downloaded' for r in rows)
            print(f'Finished: {len(rows)-failed}/{len(rows)} downloaded. Manifest: {manifest_path}')
            if failed:
                print('Run again to retry failed tracks.')
                return 1
            return 0
        finally:
            context.close()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('\nStopped. Run again to resume.', file=sys.stderr)
        sys.exit(130)
    except (RuntimeError, PlaywrightError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        sys.exit(1)
