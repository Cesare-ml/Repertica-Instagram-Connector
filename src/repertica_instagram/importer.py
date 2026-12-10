"""Turn finished slide images (exported by Repertica Studio) into connector drafts.

The slides are never cropped, resized or recoloured: they are only re-encoded as JPEG
(the only format Instagram's publishing API accepts), flattening any transparency on white.
Folder layouts understood by ``scan_calendar``::

    CALENDARIO/
      01_2026-12-10_slug/        01.png 02.png ... caption.txt [NOTA-prima-di-pubblicare.txt]
      G01_2026-12-10/            one folder per day, up to nine posts (keys G01-1, G01-2, ...)
        1_mattina_slug/          01.jpg 02.jpg ... caption.txt [NOTA-prima-di-pubblicare.txt]
        2_pranzo_slug/
      BONUS-A_slug/              (no date: evergreen, imported but not planned)
      CALENDARIO.csv             optional index: giorno;data;ora;formato;titolo;slide;cartella
      CALENDARIO.md              optional index (titles and pillars of the one-folder-per-post layout)
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo
import re
import json

from PIL import Image, ImageOps
from .validate import validate_user_tags

SLIDE_FILE = re.compile(r'(\d{2})\.(png|jpe?g)\Z', re.IGNORECASE)
ENTRY_DIR = re.compile(r'(?P<key>\d{2}|BONUS-[A-Z])_(?:(?P<date>\d{4}-\d{2}-\d{2})_)?(?P<slug>.+)\Z')
DAY_DIR = re.compile(r'G(?P<day>\d{1,3})_(?P<date>\d{4}-\d{2}-\d{2})\Z')
SLOT_DIR = re.compile(r'(?P<slot>[1-9])_(?P<part>[a-z]+)_(?P<slug>.+)\Z')
CAPTION_FILE = 'caption.txt'
NOTE_FILE = 'NOTA-prima-di-pubblicare.txt'
USER_TAGS_FILE = 'tag-instagram.json'

MAX_JPEG_BYTES = 8_000_000     # conservative: Instagram rejects larger feed images
MIN_WIDTH = 320
MAX_PIXELS = 35_000_000


@dataclass
class CalendarEntry:
    key: str
    name: str
    folder: Path
    date: str | None
    slides: list[Path] = field(default_factory=list)
    caption: str = ''
    notes: str = ''
    user_tags: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    nested: bool = False          # lives in a day folder: its slug may change without it being another post
    slot: str | None = None       # mattina / pranzo / sera


def find_slides(folder: Path) -> list[Path]:
    """01.png, 02.png ... without gaps or duplicates; 2 to 20 files."""
    found: dict[int, Path] = {}
    for path in sorted(Path(folder).iterdir()):
        match = SLIDE_FILE.fullmatch(path.name)
        if not match or not path.is_file():
            continue
        number = int(match.group(1))
        if number in found:
            raise ValueError(f'Slide {number:02d} presente due volte ({found[number].name} e {path.name})')
        found[number] = path
    if not 2 <= len(found) <= 20:
        raise ValueError(f'Servono da 2 a 20 slide numerate 01, 02, ... (trovate {len(found)})')
    expected = list(range(1, len(found) + 1))
    if sorted(found) != expected:
        raise ValueError('La numerazione delle slide ha dei buchi: ' + ', '.join(f'{n:02d}' for n in sorted(found)))
    return [found[n] for n in expected]


def encode_jpeg(source: Path, destination: Path) -> tuple[int, int]:
    """Re-encode one slide as JPEG at full resolution; returns (width, height)."""
    with Image.open(source) as opened:
        opened.load()
        if opened.width * opened.height > MAX_PIXELS:
            raise ValueError(f'{source.name}: immagine oltre 35 megapixel')
        image = ImageOps.exif_transpose(opened)
        if image.mode in ('RGBA', 'LA') or (image.mode == 'P' and 'transparency' in image.info):
            rgba = image.convert('RGBA')
            flat = Image.new('RGB', rgba.size, 'white')
            flat.paste(rgba, mask=rgba.getchannel('A'))
            image = flat
        else:
            image = image.convert('RGB')
        width, height = image.size
        if width < MIN_WIDTH:
            raise ValueError(f'{source.name}: larghezza {width}px, minimo {MIN_WIDTH}px')
        # Feed images must stay between 4:5 (portrait) and 1.91:1 (landscape).
        if width * 5 < height * 4 or width * 100 > height * 191:
            raise ValueError(f'{source.name}: proporzioni {width}x{height} fuori dal limite Instagram 4:5 – 1.91:1')
        for quality in (95, 90, 85, 80):
            image.save(destination, 'JPEG', quality=quality, optimize=True, subsampling=0)
            if destination.stat().st_size <= MAX_JPEG_BYTES:
                return width, height
        destination.unlink(missing_ok=True)
        raise ValueError(f'{source.name}: oltre {MAX_JPEG_BYTES // 1_000_000} MB anche alla qualità minima')


def convert_slides(sources: list[Path], folder: Path) -> tuple[list[str], tuple[int, int]]:
    """All slides become slide-NN.jpg in ``folder``; they must share one size."""
    folder.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    size: tuple[int, int] | None = None
    for index, source in enumerate(sources, 1):
        target = folder / f'slide-{index:02d}.jpg'
        current = encode_jpeg(Path(source), target)
        if size is None:
            size = current
        elif current != size:
            raise ValueError(f'{Path(source).name}: misura {current[0]}x{current[1]} diversa dalla prima slide '
                             f'({size[0]}x{size[1]}): Instagram ritaglierebbe le immagini')
        outputs.append(str(target.resolve()))
    assert size is not None
    return outputs, size


def source_digest(slides: list[Path], caption: str, notes: str, user_tags: list[dict] | None = None) -> str:
    """Fingerprint of everything a post is made of; a change means a new draft."""
    digest = sha256()
    for path in slides:
        digest.update(Path(path).read_bytes())
        digest.update(b'\0')
    digest.update(caption.encode('utf-8') + b'\0' + notes.encode('utf-8'))
    if user_tags:
        digest.update(b'\0user_tags\0' + json.dumps(user_tags, sort_keys=True, ensure_ascii=False).encode('utf-8'))
    return digest.hexdigest()


def read_entry(folder: Path, name: str | None = None, key: str | None = None, date: str | None = None) -> CalendarEntry:
    """Read one post folder; problems are collected instead of raised."""
    folder = Path(folder)
    match = ENTRY_DIR.fullmatch(folder.name)
    entry = CalendarEntry(key=key or (match.group('key') if match else folder.name),
                          name=name or folder.name, folder=folder,
                          date=date or (match.group('date') if match else None))
    try:
        entry.slides = find_slides(folder)
    except (ValueError, OSError) as exc:
        entry.problems.append(str(exc))
    caption_path = folder / CAPTION_FILE
    if caption_path.is_file():
        entry.caption = caption_path.read_text(encoding='utf-8-sig').strip()
    else:
        entry.problems.append(f'Manca {CAPTION_FILE}')
    note_path = folder / NOTE_FILE
    if note_path.is_file():
        entry.notes = note_path.read_text(encoding='utf-8-sig').strip()
    tags_path = folder / USER_TAGS_FILE
    if tags_path.is_file():
        try:
            entry.user_tags = validate_user_tags(json.loads(tags_path.read_text(encoding='utf-8-sig')), len(entry.slides))
        except (ValueError, OSError) as exc:
            entry.problems.append(f'Tag Instagram non validi: {exc}')
    return entry


def scan_calendar(root: Path) -> list[CalendarEntry]:
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f'Cartella calendario non trovata: {root}')
    entries: list[CalendarEntry] = []
    for path in sorted(root.iterdir()):
        if not path.is_dir() or path.name.startswith(('_', '.')):
            continue
        day = DAY_DIR.fullmatch(path.name)
        if ENTRY_DIR.fullmatch(path.name):
            entries.append(read_entry(path))
        elif day:
            for sub in sorted(path.iterdir()):
                slot = SLOT_DIR.fullmatch(sub.name) if sub.is_dir() else None
                if not slot:
                    continue
                entry = read_entry(sub, name=f'{path.name}/{sub.name}',
                                   key=f'G{int(day.group("day")):02d}-{slot.group("slot")}', date=day.group('date'))
                entry.nested, entry.slot = True, slot.group('part')
                entries.append(entry)
    keys = [entry.key for entry in entries]
    for entry in entries:
        if keys.count(entry.key) > 1:
            entry.problems.append(f'Chiave {entry.key} duplicata nel calendario')
    return entries


def parse_calendar_index(root: Path) -> dict[str, dict]:
    """What the calendar says about each post, keyed by ``CalendarEntry.name``.

    ``CALENDARIO.csv`` (``giorno;data;ora;formato;titolo;slide;cartella``) gives ``title``,
    ``format`` and a suggested ``_time``. ``CALENDARIO.md`` tables of the one-folder-per-post
    layout give ``title`` and ``pillar``: ``| # | day | title | pillar | slides | `folder` |``.
    Keys that are not valid label names (like ``_time``) never become labels.
    """
    root = Path(root)
    found: dict[str, dict] = {}
    index_file = root / 'CALENDARIO.md'
    if index_file.is_file():
        for line in index_file.read_text(encoding='utf-8-sig').splitlines():
            if not line.lstrip().startswith('|'):
                continue
            cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
            folder = next((cell.strip('`') for cell in cells if re.fullmatch(r'`[^`]+`', cell)), None)
            if not folder:
                continue
            if len(cells) >= 6:
                found[folder] = {'title': cells[2], 'pillar': cells[3]}
            elif len(cells) >= 4:
                found[folder] = {'title': cells[1], 'pillar': 'Evergreen'}
    csv_file = root / 'CALENDARIO.csv'
    if csv_file.is_file():
        with csv_file.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle, delimiter=';'):
                folder = (row.get('cartella') or '').strip().replace('\\', '/')
                if not folder:
                    continue
                item = found.setdefault(folder, {})
                if (row.get('titolo') or '').strip():
                    item['title'] = row['titolo'].strip()[:120]
                if (row.get('formato') or '').strip():
                    item['format'] = row['formato'].strip()[:120]
                if (row.get('ora') or '').strip():
                    item['_time'] = row['ora'].strip()
    return found


def parse_hhmm(text: str) -> time:
    match = re.fullmatch(r'([01]?\d|2[0-3]):([0-5]\d)', (text or '').strip())
    if not match:
        raise ValueError('Orario non valido: usa HH:MM, per esempio 18:00')
    return time(int(match.group(1)), int(match.group(2)))


def local_instant(date_text: str, hhmm: str, tz_name: str) -> datetime:
    """Wall-clock date + time in ``tz_name`` -> aware UTC instant (handles DST)."""
    day = datetime.strptime(date_text, '%Y-%m-%d')
    local = datetime.combine(day.date(), parse_hhmm(hhmm), tzinfo=ZoneInfo(tz_name))
    return local.astimezone(timezone.utc)
