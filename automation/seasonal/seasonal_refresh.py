"""Generate review-only seasonal anime wallpaper drafts using the approved V3 renderer."""
import argparse
import hashlib
import os
from datetime import date
from pathlib import Path

from PIL import Image
import artwork
from generate import render
from quality import filter_cards
from v3 import Providers, anime_card, read_json, sheet, write_json

ROOT = Path(__file__).resolve().parent
SEASONS = ('winter', 'spring', 'summer', 'fall')
DESTINATION = 'v3/anime-discover/backdrops'


def seasons(today):
    index = (today.month - 1) // 3
    return (today.year, SEASONS[index]), (today.year + int(index == 3), SEASONS[(index + 1) % 4])


def season_rows(provider, year, season):
    seen = set()
    rows = []
    for page in range(1, 7):
        data = provider.tenrai(f'seasons/{year}/{season}', sfw='true', page=page)
        for row in data.get('data', []):
            mid = row.get('mal_id')
            if not mid or mid in seen:
                continue
            seen.add(mid)
            aired = (row.get('aired') or {}).get('from')
            # Only accept explicit dates within the requested season. This also
            # avoids older carryovers or ambiguous forthcoming titles.
            if not aired:
                continue
            try:
                aired = date.fromisoformat(aired[:10])
            except (ValueError, TypeError):
                continue
            if aired.year != year or SEASONS[(aired.month - 1) // 3] != season:
                continue
            rows.append(row)
        if not data.get('pagination', {}).get('has_next_page'):
            break
    return sorted(rows, key=lambda row: row.get('members') or 0, reverse=True)


def build_target(provider, out, slug, year, season):
    artwork.load_rejections(ROOT / 'rejected-artwork.json')
    global_reject = read_json(ROOT/'v3-rejections.json').get('global', {})
    artwork.REJECTED_URLS.update(global_reject.get('urls', []))
    artwork.REJECTED_HASHES.extend(int(h, 16) for h in global_reject.get('hashes', []))
    rows = season_rows(provider, year, season)
    art = provider.art()
    seen, images, records = set(), [], []
    for row in rows[:100]:
        if len(images) >= 42:
            break
        try:
            item = anime_card(provider, art, row, seen)
        except RuntimeError:
            continue
        if item:
            image, record = item
            images.append(image)
            records.append(record)
    images, records, dropped = filter_cards(images, records, slug)
    audit = out / 'audit' / slug
    write_json(audit / 'sources.json', records)
    write_json(audit / 'dropped.json', dropped)
    result = {'slug':slug, 'year':year, 'season':season, 'verified_cards':len(records), 'eligible_titles':len(rows)}
    if len(records) < 12:
        return dict(result, status='retained', reason='Fewer than 12 verified, distinct title artworks; keep existing backdrop.')
    placement = []
    dest = out / DESTINATION / f'{slug}.webp'
    dest.parent.mkdir(parents=True, exist_ok=True)
    render(images, records=records, slug=slug, placement=placement).save(dest, 'WEBP', quality=94, method=4)
    with Image.open(dest) as image:
        assert image.size == (3840, 2160) and image.format == 'WEBP'
        image.verify()
    write_json(audit / 'placement.json', placement)
    sheet(images, records, out/'review'/f'{slug}.jpg')
    return dict(result, status='draft', file=f'{DESTINATION}/{slug}.webp', sha256=hashlib.sha256(dest.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--as-of', type=date.fromisoformat, default=date.today())
    parser.add_argument('--target', choices=['both', 'this-season', 'upcoming'], default='both')
    args = parser.parse_args()
    token = os.environ.get('TMDB_READ_ACCESS_TOKEN', '').strip()
    fanart = os.environ.get('FANART_API_KEY', '').strip()
    if not token:
        parser.error('Configure TMDB_READ_ACCESS_TOKEN as a repository Actions secret.')
    current, upcoming = seasons(args.as_of)
    provider = Providers(token, fanart, '')
    targets = [('this-season', current), ('upcoming', upcoming)]
    results = []
    for slug, (year, season) in targets:
        if args.target not in ('both', slug):
            continue
        print(f'{slug}: {season.title()} {year}', flush=True)
        try:
            result = build_target(provider, args.output, slug, year, season)
        except Exception as exc:
            # Do not expose provider URLs, credentials, or full exceptions.
            result = {'slug':slug, 'year':year, 'season':season, 'status':'failed', 'reason':type(exc).__name__}
        results.append(result)
        print(f'{slug}: {result["status"]}', flush=True)
    write_json(args.output/'manifest.json', {'as_of':args.as_of.isoformat(), 'review_required':True, 'targets':results})
    if not any(row['status'] == 'draft' for row in results):
        raise SystemExit('No usable drafts; existing published images were not changed.')


if __name__ == '__main__':
    main()
