#!/usr/bin/env python3
"""Keep the site under the 1 GB that GitHub Pages allows.

    python3 tools/make_room.py site

Each model has its last two forecasts in the site: the newest, and the one before for pages that still have the last index. A page asks for
a new index every ten minutes, and at once when a file is gone. So when all of it is too much, the older ones can go, beginning with the model
whose newest forecast has been there for the longest. The newest ones always stay.
"""
import json
import pathlib
import shutil
import sys

MOST = 970e6  # bytes. The files are packed for GitHub, which adds up to 1 kB to each of several thousand


def size(folder):
    return sum(file.stat().st_size for file in folder.rglob('*') if file.is_file())


def main(site):
    site, spare = pathlib.Path(site), []
    for index in site.glob('data/*/index.json'):
        newest = json.loads(index.read_text(encoding='utf-8')).get('folder')
        if not newest:
            continue  # the clouds, which have no forecasts
        spare += [(index.stat().st_mtime, folder) for folder in index.parent.iterdir() if folder.is_dir() and folder.name != newest]
    total = size(site)
    for _, folder in sorted(spare):
        if total <= MOST:
            break
        total -= size(folder)
        shutil.rmtree(folder)
        print(f'room: without {folder.relative_to(site)}')
    print(f'room: {total / 1e6:.0f} MB')
    if total > MOST:
        print(f'::warning::The site has {total / 1e6:.0f} MB, and GitHub Pages allows 1000.')


if __name__ == '__main__':
    main(sys.argv[1])
