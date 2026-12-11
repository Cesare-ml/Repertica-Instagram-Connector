"""What a post is made of: one photo, a carousel of photos, a video (a reel), or a story (a photo or a short video).

Photos are never cropped: when their shapes differ, each one is placed whole on a common background. Videos are
not re-encoded: the program only reads their length and size, and moves their index to the front of the file, as
Instagram asks (phones write it at the end).
"""
from __future__ import annotations

import shutil
import struct
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageOps

from .render import get_font

PHOTO_SUFFIXES = ('.jpg', '.jpeg', '.png', '.webp')
VIDEO_SUFFIXES = ('.mp4', '.mov')
MAX_PHOTOS = 20
MIN_PHOTO_SIDE = 320
MAX_PIXELS = 35_000_000
MAX_JPEG_BYTES = 8_000_000
# Instagram's limits for a reel (Meta's documentation, checked 2026-12).
MAX_VIDEO_BYTES = 300_000_000
MIN_VIDEO_SECONDS = 3
MAX_VIDEO_SECONDS = 15 * 60
MAX_VIDEO_WIDTH = 1920
# A story: shorter and lighter than a reel, and shown full screen.
MAX_STORY_SECONDS = 60
MAX_STORY_BYTES = 100_000_000
STORY_SIZE = (1080, 1920)
# Feed images must stay between 4:5 (portrait) and 1.91:1 (landscape).
NARROWEST, WIDEST = 0.8, 1.91
POST_WIDTH = 1080
BACKGROUNDS = {'white': '#FFFFFF', 'paper': '#F3F0E9', 'black': '#101010'}
BROKEN_VIDEO = 'Il file video è rovinato o non è un MP4/MOV'


def kind_of(manifest: dict) -> str:
    """'story', 'reel', 'photo' or 'carousel'."""
    if manifest.get('kind') in ('reel', 'story'):
        return manifest['kind']
    return 'photo' if len(manifest.get('images') or []) == 1 else 'carousel'


def hosted_files(manifest: dict) -> list[str]:
    """The files Instagram has to download, in the order publishing needs them.

    For a reel: the video, then the cover only when the owner chose one (otherwise Instagram takes a frame).
    For a story: its one file.
    """
    images = list(manifest.get('images') or [])
    if kind_of(manifest) == 'story':
        return [manifest['video']] if manifest.get('video') else images[:1]
    if kind_of(manifest) == 'reel':
        return [manifest['video'], *(images[:1] if manifest.get('cover_chosen') else [])]
    return images


def is_video(path_or_url: str) -> bool:
    return urlsplit(str(path_or_url)).path.lower().endswith(VIDEO_SUFFIXES) or str(path_or_url).lower().endswith(VIDEO_SUFFIXES)


# --- photos ---------------------------------------------------------------------------------

def open_photo(path: Path) -> Image.Image:
    """The photo upright and ready to be placed (transparency kept for the caller to flatten)."""
    path = Path(path)
    if path.suffix.lower() not in PHOTO_SUFFIXES:
        raise ValueError(f'{path.name}: usa foto JPG, PNG o WebP')
    try:
        with Image.open(path) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ValueError(f'{path.name}: immagine oltre 35 megapixel, riducila')
            opened.load()
            image = ImageOps.exif_transpose(opened).convert('RGBA')
    except (OSError, Image.DecompressionBombError):
        raise ValueError(f'{path.name}: non riesco ad aprire questa immagine') from None
    if min(image.size) < MIN_PHOTO_SIDE:
        raise ValueError(f'{path.name}: troppo piccola ({image.width}×{image.height}), servono almeno {MIN_PHOTO_SIDE} punti per lato')
    return image


def post_size(first: tuple[int, int]) -> tuple[int, int]:
    """The shape of the post follows the first photo, within what Instagram accepts."""
    ratio = min(WIDEST, max(NARROWEST, first[0] / first[1]))
    height = round(POST_WIDTH / ratio)
    # Rounding must never step outside the limits.
    height = min(height, int(POST_WIDTH / NARROWEST))
    while POST_WIDTH / height > WIDEST:
        height += 1
    return POST_WIDTH, height


def fit_photos(sources: list[Path], folder: Path, background: str = 'paper') -> tuple[list[str], tuple[int, int]]:
    """Every photo becomes slide-NN.jpg, whole, on a canvas of one common size."""
    if not 1 <= len(sources) <= MAX_PHOTOS:
        raise ValueError(f'Scegli da 1 a {MAX_PHOTOS} foto')
    if background not in BACKGROUNDS:
        raise ValueError('Sfondo non valido')
    folder.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    size = None
    for number, source in enumerate(sources, 1):
        photo = open_photo(Path(source))
        if size is None:
            size = post_size(photo.size)
        placed = ImageOps.contain(photo, size, Image.Resampling.LANCZOS)
        canvas = Image.new('RGB', size, BACKGROUNDS[background])
        canvas.paste(placed, ((size[0] - placed.width) // 2, (size[1] - placed.height) // 2), placed)
        target = folder / f'slide-{number:02d}.jpg'
        for quality in (95, 90, 85, 80):
            canvas.save(target, 'JPEG', quality=quality, optimize=True, subsampling=0)
            if target.stat().st_size <= MAX_JPEG_BYTES:
                break
        outputs.append(str(target.resolve()))
    return outputs, size


def fit_story(source: Path, target: Path, background: str = 'black') -> None:
    """The photo whole, on a full phone screen."""
    if background not in BACKGROUNDS:
        raise ValueError('Sfondo non valido')
    placed = ImageOps.contain(open_photo(Path(source)), STORY_SIZE, Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', STORY_SIZE, BACKGROUNDS[background])
    canvas.paste(placed, ((STORY_SIZE[0] - placed.width) // 2, (STORY_SIZE[1] - placed.height) // 2), placed)
    for quality in (95, 90, 85, 80):
        canvas.save(target, 'JPEG', quality=quality, optimize=True, subsampling=0)
        if target.stat().st_size <= MAX_JPEG_BYTES:
            break


# --- videos ---------------------------------------------------------------------------------
# An MP4/MOV file is a list of boxes: [size][4-letter name][content]. 'moov' is the index, 'mdat' the data.

def _boxes(handle, start: int, end: int):
    position = start
    while position + 8 <= end:
        handle.seek(position)
        size, name = struct.unpack('>I4s', handle.read(8))
        header = 8
        if size == 1:
            size = struct.unpack('>Q', handle.read(8))[0]
            header = 16
        elif size == 0:
            size = end - position
        if size < header or position + size > end:
            raise ValueError(BROKEN_VIDEO)
        yield name, position, header, size
        position += size


def probe_video(path: Path) -> dict:
    """{'seconds', 'width', 'height', 'bytes'} read from the file itself; width and height as the video is shown."""
    path = Path(path)
    total = path.stat().st_size
    seconds = None
    width = height = 0
    try:
        with path.open('rb') as handle:
            moov = next((box for box in _boxes(handle, 0, total) if box[0] == b'moov'), None)
            if moov is None:
                raise ValueError(BROKEN_VIDEO)
            for name, position, header, size in list(_boxes(handle, moov[1] + moov[2], moov[1] + moov[3])):
                if name == b'mvhd':
                    handle.seek(position + header)
                    data = handle.read(32)
                    scale, length = struct.unpack('>IQ', data[20:32]) if data[0] == 1 else struct.unpack('>II', data[12:20])
                    seconds = length / scale if scale else None
                elif name == b'trak':
                    for inner, at, head, long in list(_boxes(handle, position + header, position + size)):
                        if inner != b'tkhd':
                            continue
                        handle.seek(at + head)
                        data = handle.read(long - head)
                        wide, tall = (value >> 16 for value in struct.unpack('>II', data[-8:]))
                        a, b = struct.unpack('>ii', data[-44:-36])      # the turn the player applies
                        if a == 0 and b != 0:
                            wide, tall = tall, wide
                        if wide * tall > width * height:
                            width, height = wide, tall
    except (OSError, struct.error, IndexError):
        raise ValueError(BROKEN_VIDEO) from None
    if seconds is None or not width:
        raise ValueError(BROKEN_VIDEO)
    return {'seconds': seconds, 'width': width, 'height': height, 'bytes': total}


def video_problem(info: dict, story: bool = False) -> str | None:
    """Why Instagram would refuse this video, in words for the owner; None when it is fine."""
    heaviest = MAX_STORY_BYTES if story else MAX_VIDEO_BYTES
    if info['bytes'] > heaviest:
        return (f'Il video pesa {info["bytes"] / 1_000_000:.0f} MB: per {"una storia" if story else "un reel"} '
                f'Instagram ne accetta al massimo {heaviest // 1_000_000}')
    if info['seconds'] < MIN_VIDEO_SECONDS:
        return 'Il video è troppo corto: servono almeno 3 secondi'
    if story and info['seconds'] > MAX_STORY_SECONDS:
        return 'Il video è troppo lungo per una storia: al massimo 60 secondi'
    if info['seconds'] > MAX_VIDEO_SECONDS:
        return 'Il video è troppo lungo: al massimo 15 minuti'
    if info['width'] > MAX_VIDEO_WIDTH:
        return (f'Il video è largo {info["width"]} punti: Instagram arriva a {MAX_VIDEO_WIDTH}. '
                'Esportalo in 1080p (Full HD) e riprova')
    return None


def _move_offsets(index: bytearray, start: int, end: int, low: int, high: int, by: int) -> None:
    """The index says where each piece of data is in the file: add ``by`` to those that are about to move."""
    position = start
    while position + 8 <= end:
        size, name = struct.unpack('>I4s', index[position:position + 8])
        if size < 8 or position + size > end:
            raise ValueError(BROKEN_VIDEO)
        if name in (b'trak', b'mdia', b'minf', b'stbl'):
            _move_offsets(index, position + 8, position + size, low, high, by)
        elif name in (b'stco', b'co64'):
            code, width = ('>I', 4) if name == b'stco' else ('>Q', 8)
            count = struct.unpack('>I', index[position + 12:position + 16])[0]
            for entry in range(count):
                at = position + 16 + entry * width
                value = struct.unpack(code, index[at:at + width])[0]
                if low <= value < high:
                    index[at:at + width] = struct.pack(code, value + by)
        position += size


def copy_with_index_first(source: Path, target: Path) -> None:
    """Copy the video, with the index before the data. Nothing is re-encoded."""
    source, target = Path(source), Path(target)
    total = source.stat().st_size
    with source.open('rb') as handle:
        top = list(_boxes(handle, 0, total))
        names = [box[0] for box in top]
        if b'moov' not in names or b'mdat' not in names or names.index(b'moov') < names.index(b'mdat'):
            shutil.copyfile(source, target)
            return
        moov, data = top[names.index(b'moov')], top[names.index(b'mdat')]
        handle.seek(moov[1])
        index = bytearray(handle.read(moov[3]))
        if moov[2] != 8 or b'cmov' in index[:64]:
            shutil.copyfile(source, target)            # an unusual index: leave the file as it is
            return
        _move_offsets(index, 8, len(index), data[1], moov[1], len(index))
        with target.open('wb') as out:
            for name, position, _header, size in top:
                if position == moov[1]:
                    continue
                if position == data[1]:
                    out.write(index)
                handle.seek(position)
                remaining = size
                while remaining:
                    block = handle.read(min(remaining, 1 << 20))
                    if not block:
                        raise ValueError(BROKEN_VIDEO)
                    out.write(block)
                    remaining -= len(block)


_digests: dict[tuple[str, int, int], bytes] = {}


def file_digest(path: Path) -> bytes:
    """SHA-256 of a big file, remembered while it does not change (a video is read on every look at the calendar)."""
    path = Path(path)
    stat = path.stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _digests:
        digest = sha256()
        with path.open('rb') as handle:
            for block in iter(lambda: handle.read(1 << 20), b''):
                digest.update(block)
        _digests[key] = digest.digest()
    return _digests[key]


def save_cover(data: bytes, path: Path) -> None:
    """The cover the owner chose, as the JPEG Instagram wants."""
    if len(data) > 15_000_000:
        raise ValueError('La copertina pesa troppo')
    try:
        with Image.open(BytesIO(data)) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ValueError('La copertina è troppo grande')
            image = ImageOps.exif_transpose(opened).convert('RGB')
    except (OSError, Image.DecompressionBombError):
        raise ValueError('La copertina non è un\'immagine che riesco ad aprire') from None
    image.thumbnail((POST_WIDTH, 1920), Image.Resampling.LANCZOS)
    image.save(path, 'JPEG', quality=92, optimize=True)


def placeholder_cover(path: Path, title: str) -> None:
    """The picture shown in the app for a reel whose cover Instagram will take from the video."""
    image = Image.new('RGB', (POST_WIDTH, 1920), '#1d1320')
    draw = ImageDraw.Draw(image)
    draw.polygon([(450, 800), (450, 1080), (690, 940)], fill='#F6F1E7')
    words, lines = (title or 'Reel').split(), ['']
    font = get_font(52, True)
    for word in words:
        candidate = f'{lines[-1]} {word}'.strip()
        if draw.textlength(candidate, font=font) <= 900 or not lines[-1]:
            lines[-1] = candidate
        elif len(lines) < 3:
            lines.append(word)
        else:
            break
    for number, line in enumerate(lines):
        width = draw.textlength(line, font=font)
        draw.text(((POST_WIDTH - width) / 2, 1200 + number * 74), line[:40], font=font, fill='#D4AB7C')
    image.save(path, 'JPEG', quality=90)
