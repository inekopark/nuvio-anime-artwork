"""Copy only approved-path, validated WebP candidates into a checked-out review branch."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

drafts, repo = (Path(p).resolve() for p in sys.argv[1:])
manifest = json.loads((drafts/'manifest.json').read_text(encoding='utf-8'))
assert manifest['review_required'] is True
allowed = {'this-season', 'upcoming'}
staged = set()
for entry in manifest['targets']:
    if entry['status'] != 'draft':
        continue
    slug = entry['slug']
    assert slug in allowed and slug not in staged and entry['verified_cards'] >= 12
    relative = f'v3/anime-discover/backdrops/{slug}.webp'
    assert entry['file'] == relative
    source = drafts/relative
    assert hashlib.sha256(source.read_bytes()).hexdigest() == entry['sha256']
    with Image.open(source) as im:
        assert im.format == 'WEBP' and im.size == (3840, 2160)
        im.load()
    destination = repo/relative
    assert destination.is_file(), 'Never create an unexpected publishing path'
    shutil.copyfile(source, destination)
    staged.add(slug)
assert staged, 'No draft files to stage'
print('Review only:', ', '.join(sorted(staged)))
