"""Small cover pictures for the desktop app's lists (a slide is 1080x1350 and ~400 KB: 274 of them are too heavy)."""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image

THUMB_WIDTH = 240            # the calendar rows show a ~60 px wide cover, twice that for a sharp screen
GRID_WIDTH = 400             # the profile preview shows covers up to ~300 px wide: sharp enough to read their lettering
THUMB_FOLDER = 'cache/thumbs'


def thumb_path(data_dir: Path, draft_id: str, width: int = THUMB_WIDTH) -> Path:
    return Path(data_dir) / THUMB_FOLDER / f'{draft_id}-{int(width)}.jpg'


def ensure_thumb(source: Path, target: Path, width: int = THUMB_WIDTH) -> Path:
    """Make (or reuse) a JPEG of at most ``width`` pixels. The original is never touched.

    A draft id never changes its pictures (a re-import makes a new id), so a thumbnail that is newer than its
    source is always still right.
    """
    source, target = Path(source), Path(target)
    if target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as opened:
        if opened.format == 'JPEG':
            opened.draft('RGB', (width, round(width * 1.4)))     # the decoder skips most of the work
        picture = opened.convert('RGB')
    picture.thumbnail((width, round(width * 1.4)), Image.Resampling.LANCZOS)
    temporary = target.with_name(target.name + '.tmp')
    try:
        picture.save(temporary, 'JPEG', quality=82, optimize=True)
        os.replace(temporary, target)         # never leave half a file for the app to read
    finally:
        if temporary.exists():
            temporary.unlink()
    return target
