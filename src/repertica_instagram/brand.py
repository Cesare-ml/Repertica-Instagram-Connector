"""Whose name and logo go on the slides the program draws.

Each user sets their own. Without a choice the slides carry the user's @name; the bundled Repertica mark is used
only by the Repertica account itself. (Posts made from photos or videos are never marked.)
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from .settings import Settings

FILE = 'brand.json'
LOGO = 'brand-logo.png'
HOUSE_ACCOUNT = 'repertica'


def read(data_dir: Path) -> dict:
    try:
        saved = json.loads((Path(data_dir) / FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def brand_for(settings: Settings) -> dict:
    """{'logo': picture or None, 'name': text on the slides, 'house': the built-in Repertica look}."""
    saved = read(settings.data_dir)
    logo = Path(settings.data_dir) / LOGO
    chosen = str(logo) if logo.is_file() else (settings.logo_path or None)
    name = str(saved.get('name') or '').strip()
    if not name and settings.expected_username.lower() == HOUSE_ACCOUNT:
        return {'logo': chosen, 'name': 'REPERTICA  /  ARTE INDIPENDENTE', 'house': True}
    if not name and settings.expected_username:
        name = '@' + settings.expected_username
    return {'logo': chosen, 'name': name, 'house': False}


def save(data_dir: Path, name: str, logo: Path | None = None, remove_logo: bool = False) -> None:
    data_dir = Path(data_dir)
    name = ' '.join(str(name or '').split())
    if len(name) > 40:
        raise ValueError('Il nome è troppo lungo: al massimo 40 caratteri')
    target = data_dir / LOGO
    if logo is not None:
        logo = Path(logo)
        if not logo.is_file() or logo.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
            raise ValueError('Scegli un\'immagine PNG, JPG o WebP per il logo')
        try:
            with Image.open(logo) as opened:
                if opened.width * opened.height > 15_000_000:
                    raise ValueError('Il logo è troppo grande')
                picture = opened.convert('RGBA')
        except (OSError, Image.DecompressionBombError):
            raise ValueError('Non riesco ad aprire questo logo') from None
        picture.thumbnail((620, 150), Image.Resampling.LANCZOS)
        picture.save(target, 'PNG')
    elif remove_logo:
        target.unlink(missing_ok=True)
    (data_dir / FILE).write_text(json.dumps({'name': name}, ensure_ascii=False), encoding='utf-8')
