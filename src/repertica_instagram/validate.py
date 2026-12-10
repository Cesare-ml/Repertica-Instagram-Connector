"""Input validation (especially values supplied by AI clients)."""
from datetime import datetime, timezone
from ipaddress import ip_address
from urllib.parse import urlsplit
import re
import math


def validate_public_https_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 2048:
        raise ValueError('URL deve essere una stringa HTTPS corta')
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('URL immagine deve essere HTTPS pubblico senza credenziali')
    name = parsed.hostname.lower()
    if name in ('localhost',) or name.endswith(('.localhost', '.local', '.internal')):
        raise ValueError('URL locale non raggiungibile da Instagram')
    try:
        addr = ip_address(name)
    except ValueError:
        pass
    else:
        if not addr.is_global:
            raise ValueError('IP privato/locale non ammesso')
    return url


# Draft text that must never reach a public profile: "[FINAL]", "[N]", TODO...
PLACEHOLDER = re.compile(r'\[[A-Z][A-Z0-9 _-]{0,24}\]|\b(?:TODO|TBD|XXX|LOREM|DA COMPLETARE)\b')
HASHTAG = re.compile(r'(?<![\w&])#\w+')
MENTION = re.compile(r'(?<![\w@.&])@\w[\w.]*')       # not the "@" inside an e-mail address


def find_placeholders(text: str) -> list[str]:
    """Unfilled placeholders in a caption; order kept, duplicates removed."""
    return list(dict.fromkeys(PLACEHOLDER.findall(text or '')))


CAPTION_LIMITS = {'length': 2200, 'hashtags': 30, 'mentions': 20}


def caption_stats(caption: str) -> dict:
    """What the editor shows while the owner types: the same counts validate_caption enforces."""
    text = caption if isinstance(caption, str) else ''
    return {'length': len(text), 'hashtags': len(HASHTAG.findall(text)), 'mentions': len(MENTION.findall(text)),
            'placeholders': find_placeholders(text), 'limits': dict(CAPTION_LIMITS)}


def validate_caption(caption: str) -> str:
    if not isinstance(caption, str) or not caption.strip():
        raise ValueError('Inserisci una caption non vuota')
    if len(caption) > 2200:
        raise ValueError('Caption oltre 2200 caratteri')
    if len(HASHTAG.findall(caption)) > 30:
        raise ValueError('Instagram accetta al massimo 30 hashtag per caption')
    if len(MENTION.findall(caption)) > 20:
        raise ValueError('Instagram accetta al massimo 20 menzioni (@) per caption')
    return caption.strip()


def parse_datetime(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (ValueError, AttributeError) as exc:
        raise ValueError('Usa ISO 8601 con fuso, esempio 2026-12-10T18:00:00+01:00') from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError('La data deve includere il fuso orario (+01:00, Z, ecc.)')
    return dt.astimezone(timezone.utc)


def validate_media_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'\d{6,30}', value):
        raise ValueError('ID Instagram non valido')
    return value


def validate_user_tags(tags, slide_count: int) -> list[dict]:
    """Explicit Instagram photo tags; coordinates and slide are part of the reviewed manifest."""
    if tags is None:
        return []
    if not isinstance(tags, list) or len(tags) > 100:
        raise ValueError('I tag Instagram devono essere una lista di massimo 100 elementi')
    clean = []
    for tag in tags:
        if not isinstance(tag, dict) or set(tag) != {'slide', 'username', 'x', 'y'}:
            raise ValueError('Ogni tag Instagram richiede slide, username, x e y')
        slide, username, x, y = tag['slide'], tag['username'], tag['x'], tag['y']
        if isinstance(slide, bool) or not isinstance(slide, int) or not 1 <= slide <= slide_count:
            raise ValueError('Il numero di slide del tag Instagram non è valido')
        if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._]{0,29}', username):
            raise ValueError('Username Instagram del tag non valido: usa il nome senza @')
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in (x, y)):
            raise ValueError('Le coordinate del tag Instagram devono essere fra 0 e 1')
        clean.append({'slide': slide, 'username': username, 'x': float(x), 'y': float(y)})
    if any(sum(1 for tag in clean if tag['slide'] == n) > 20 for n in range(1, slide_count + 1)):
        raise ValueError('Massimo 20 tag Instagram per slide')
    return clean
