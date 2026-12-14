"""Build static MAL TV season catalogs for Nuvio's Anime Archive."""

import argparse
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


SEASONS = ("winter", "spring", "summer", "fall")
MANIFEST_ID = "com.inekopark.nuvio.animearchive.pilot"
ARCHIVE_MANIFEST_ID = "com.inekopark.nuvio.animearchive"
CATALOG_TYPE = "anime"
API = "https://api.tenrai.org/v1"
PAGE_SIZE = 20


def read_page(year, season, page):
    request = Request(
        f"{API}/seasons/{year}/{season}?page={page}&limit=25",
        headers={"User-Agent": "NuvioAnimeArchivePilot/1.0"},
    )
    for attempt in range(4):
        time.sleep(0.45)
        try:
            with urlopen(request, timeout=30) as response:
                data = json.load(response)
            if data["pagination"]["current_page"] != page or not data["data"]:
                raise ValueError(f"Unexpected response for {season} {year} page {page}")
            return data
        except (HTTPError, URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == 3:
                raise
            retry_after = (getattr(error, "headers", None) or {}).get("Retry-After", "")
            time.sleep(max(2 ** attempt, int(retry_after) if retry_after.isdecimal() else 0))


def is_safe_tv(item):
    explicit_ids = {12, 49}
    tags = {
        tag["mal_id"]
        for group in ("genres", "explicit_genres", "demographics")
        for tag in item.get(group, [])
    }
    return item["type"] == "TV" and item.get("rating") != "Rx - Hentai" and not tags & explicit_ids


def read_season(year, season):
    first = read_page(year, season, 1)
    pages = first["pagination"]["last_visible_page"]
    entries = {}
    for page in range(1, pages + 1):
        result = first if page == 1 else read_page(year, season, page)
        if result["pagination"]["last_visible_page"] != pages:
            raise ValueError(f"{season} {year} changed while fetching. Try again.")
        for item in result["data"]:
            entries.setdefault(item["mal_id"], item)
    tv = sorted(
        (item for item in entries.values() if is_safe_tv(item)),
        key=lambda item: item.get("popularity") or float("inf"),
    )
    if not tv:
        raise ValueError(f"No safe TV entries found for {season} {year}")
    print(f"{season.title()} {year}: {len(tv)} TV entries across {pages} upstream pages", flush=True)
    return tv


def preview(item, year):
    poster = item["images"]["jpg"]["image_url"]
    if not poster.startswith("https://cdn.myanimelist.net/"):
        raise ValueError(f"Missing MAL poster for {item['mal_id']}")
    return {
        "id": f"mal:{item['mal_id']}",
        "type": "series",
        "name": item.get("title_english") or item["title"],
        "poster": poster,
        "posterShape": "poster",
        "releaseInfo": str(year),
    }


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_feeds(destination, feeds, pilot):
    catalogs = []
    for (year, season), metas in feeds.items():
        catalog_id = f"{season}_{year}"
        path = destination / "catalog" / CATALOG_TYPE / catalog_id
        write_json(path.with_suffix(".json"), {"metas": metas[:PAGE_SIZE]})
        pages = {len(metas)}
        for offset in range(PAGE_SIZE, len(metas), PAGE_SIZE):
            write_json(path / f"skip={offset}.json", {"metas": metas[offset:offset + PAGE_SIZE]})
            pages.add(offset)
        write_json(path / f"skip={len(metas)}.json", {"metas": []})
        for old_page in path.iterdir():
            match = re.fullmatch(r"skip=(\d+)\.json", old_page.name)
            if match and int(match[1]) not in pages and old_page.is_file():
                old_page.unlink()
        catalogs.append({
            "id": catalog_id,
            "type": CATALOG_TYPE,
            "name": f"🍥 {season.title()} {year}" + (" Pilot" if pilot else ""),
            "pageSize": PAGE_SIZE,
            "extra": [{"name": "skip"}],
        })
    write_json(destination / "manifest.json", {
        "id": MANIFEST_ID if pilot else ARCHIVE_MANIFEST_ID,
        "version": "0.1.0",
        "name": "Nuvio Anime Archive 2024 Pilot" if pilot else "Nuvio Anime Archive",
        "description": "Prebuilt, popularity-ranked MyAnimeList TV seasons with MAL posters.",
        "resources": ["catalog"],
        "types": [CATALOG_TYPE],
        "idPrefixes": ["mal:"],
        "catalogs": catalogs,
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--years", type=int, nargs="+", help="Years to snapshot, newest first")
    args = parser.parse_args()
    years = sorted(set(args.years or [2024]), reverse=True)
    feeds = {
        (year, season): [preview(item, year) for item in read_season(year, season)]
        for year in years
        for season in SEASONS
    }
    write_feeds(args.destination, feeds, pilot=args.years is None)


if __name__ == "__main__":
    main()
