"""Comment automations: a comment under a post triggers a private reply (a DM) and, when wanted, a public reply.

The rules cover matching, variables, rotation of the public replies and one answer per person. This module is
pure: no database, no network, no clock except what the caller passes in. ``automation_runner`` does the I/O.

Meta's rules this code is built around (checked in Meta's documentation, 2026-12):
- a private reply goes to the author of a comment, once per comment, within 7 days of the comment;
- at most 750 private replies per hour for the whole account;
- only people with a role on the app receive them until the app has Advanced Access (App Review).
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from .meta import MetaNetworkError
from .validate import validate_media_id, validate_public_https_url

MATCH_MODES = {
    'ANY_TERM': 'Almeno una parola',
    'ALL_TERMS': 'Tutte le parole',
    'EXACT_COMMENT': 'Commento esatto',
    'CONTAINS_TEXT': 'Contiene il testo',
}
DEDUPE_MODES = {
    'ONCE_PER_USER': 'Una volta per persona',
    'ONCE_PER_COMMENT': 'Una volta per commento',
}

NAME_MAX = 80
LABEL_MAX = 140
KEYWORD_MAX = 80
KEYWORDS_MAX = 30
DM_MAX_BYTES = 1000                 # Meta: the text of a message is at most 1000 bytes (UTF-8)
REPLY_MAX_CHARS = 300
VARIANTS_MAX = 10
TITLE_MAX = 100
URL_MAX = 500
USERNAME_MAX = 30                   # Instagram user names are at most 30 characters
COMMENT_ECHO_MAX = 200              # how much of the comment {{commento}} may repeat
CONTAINS_MIN = 3                    # "Contiene il testo" with a shorter word would fire on almost any comment

REPLY_WINDOW = timedelta(days=7)    # Meta: a private reply is possible for 7 days after the comment
REPLY_WINDOW_MARGIN = timedelta(hours=1)    # the runner gives up a little before the limit instead of at it
SCAN_OVERLAP = timedelta(minutes=15)        # comments are read again from this far back: the list lags a little

DM_PLACEHOLDERS = ('username', 'commento', 'data', 'ora', 'link', 'titolo')
REPLY_PLACEHOLDERS = ('username', 'data', 'ora', 'titolo')
PLACEHOLDER = re.compile(r'\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}')
RESIDUAL = re.compile(r'\{\{[^{}]*\}\}')

# What a definition is: the fields the owner confirms when activating (the digest covers exactly these).
CONTENT_FIELDS = ('media_id', 'match_mode', 'keywords', 'dm_text', 'destination_url', 'destination_title',
                  'reply_enabled', 'reply_variants', 'dedupe_mode', 'starts_at', 'ends_at', 'include_existing')

# Why a comment was not answered, or an answer did not go through: the sentence the app shows.
REASONS = {
    'SELF_COMMENT': "È un commento del tuo stesso account: l'automazione non risponde a se stessa.",
    'WINDOW_EXPIRED': 'Il commento ha più di 7 giorni: Meta non permette più il messaggio privato.',
    'DUPLICATE_USER': 'Questa persona aveva già ricevuto la risposta di questa automazione.',
    'MISSING_USER': 'Meta non ha indicato chi ha scritto il commento: non si può evitare di rispondere due volte alla stessa persona.',
    'NOT_RENDERABLE': 'Il messaggio non si può comporre con i dati di questo commento.',
    'DM_TOO_LONG': 'Il messaggio, con i dati di questo commento, supera i 1000 byte consentiti da Meta.',
    'AUTOMATION_ENDED': "L'automazione è terminata prima che il messaggio partisse.",
    'AUTOMATION_EDITED': "L'automazione è stata modificata prima che il messaggio partisse.",
    'AUTOMATION_INACTIVE': "L'automazione non era più attiva quando è toccato a questo commento.",
    'DISMISSED': 'Messo da parte da te.',
    'META_REFUSED': 'Meta ha rifiutato il messaggio.',
    'RETRY_EXHAUSTED': 'Meta ha risposto con un errore anche dopo più tentativi.',
    'UNCERTAIN': 'Non è certo che il messaggio sia partito: la risposta di Meta non è arrivata. Controlla su Instagram prima di riprovare.',
    'INTERRUPTED': 'Il programma si è fermato mentre inviava: non è certo che il messaggio sia partito. Controlla su Instagram prima di riprovare.',
}


# --- text ---------------------------------------------------------------------------------------
_APOSTROPHES = re.compile("['’‘‛`´]")
_EMPHATIC_RUN = re.compile(r'([^\W\d_])\1{2,}')      # a letter stretched three or more times: "mangoooo"
_NON_WORD = re.compile(r'[\W_]+')                    # anything that is not a letter or a digit


def _strip_marks(text: str) -> str:
    return ''.join(ch for ch in unicodedata.normalize('NFKD', text) if not unicodedata.category(ch).startswith('M'))


def normalize_text(value: str) -> str:
    """Comments and words compared the same way: no accents, no capitals, no punctuation, "mangoooo" = "mango".

    Only runs of three or more are collapsed, so "palla" stays different from "pala".
    """
    text = _strip_marks(value or '').lower()
    text = _strip_marks(text)                        # a capital letter can lower into letter + mark
    text = _EMPHATIC_RUN.sub(r'\1', text)
    text = _APOSTROPHES.sub(' ', text)
    return _NON_WORD.sub(' ', text).strip()


def contains_whole_term(normalized_text: str, normalized_term: str) -> bool:
    return bool(normalized_term) and f' {normalized_term} ' in f' {normalized_text} '


def match_comment(comment: str, keywords: list[str], mode: str) -> dict:
    """Does the comment fire the automation? See MATCH_MODES.

    Returns matched, the winning keyword (the longest one that matched, then the first in order), every keyword that
    matched, and for "all the words" the ones still missing.
    """
    normalized = normalize_text(comment)
    candidates = [(index, text, normalize_text(text)) for index, text in enumerate(keywords)]
    candidates = [item for item in candidates if item[2]]

    def hit(term: str) -> bool:
        if mode == 'EXACT_COMMENT':
            return normalized == term
        if mode == 'CONTAINS_TEXT':
            return term in normalized
        return contains_whole_term(normalized, term)

    found = [item for item in candidates if hit(item[2])]
    matched = len(found) == len(candidates) > 0 if mode == 'ALL_TERMS' else bool(found)
    winner = None
    if matched:
        winner = sorted(found, key=lambda item: (-len(item[2]), item[0]))[0][1]
    return {'matched': matched, 'normalized_comment': normalized, 'keyword': winner,
            'matched_keywords': [item[1] for item in found],
            'missing_keywords': [item[1] for item in candidates if item not in found] if mode == 'ALL_TERMS' else []}


# --- messages -----------------------------------------------------------------------------------
def dm_bytes(text: str) -> int:
    return len(text.encode('utf-8'))


def placeholders_in(template: str) -> list[str]:
    return list(dict.fromkeys(match.group(1) for match in PLACEHOLDER.finditer(template or '')))


def render_template(template: str, context: dict, allowed: tuple[str, ...] = DM_PLACEHOLDERS) -> dict:
    """Fill {{variables}}. Anything unknown, empty or left over means "do not send": a message with a hole in it
    ("Ciao {{username}}") is worse than none.
    """
    names = [match.group(1) for match in PLACEHOLDER.finditer(template or '')]
    unsupported = list(dict.fromkeys(name for name in names if name not in allowed))
    missing = list(dict.fromkeys(name for name in names if name in allowed and not context.get(name)))
    if unsupported or missing:
        return {'rendered': None, 'placeholders': names, 'unsupported': unsupported, 'missing': missing,
                'residual': RESIDUAL.findall(template or '')}
    rendered = PLACEHOLDER.sub(lambda match: str(context[match.group(1)]), template)
    residual = RESIDUAL.findall(rendered)
    return {'rendered': None if residual else rendered, 'placeholders': names, 'unsupported': [], 'missing': [],
            'residual': residual}


def safe_value(value, limit: int) -> str:
    """Text that came from somebody else, made safe to put in a template: one line, no braces, bounded."""
    text = ' '.join(str(value or '').replace('{', ' ').replace('}', ' ').split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def build_context(definition: dict, comment: dict, local_now: datetime, echo_limit: int = COMMENT_ECHO_MAX) -> dict:
    return {
        'username': safe_value(comment.get('username'), USERNAME_MAX),
        'commento': safe_value(comment.get('text'), echo_limit),
        'data': local_now.strftime('%d/%m/%Y'),
        'ora': local_now.strftime('%H:%M'),
        'link': definition.get('destination_url') or '',
        'titolo': safe_value(definition.get('destination_title'), TITLE_MAX),
    }


def render_dm(definition: dict, comment: dict, local_now: datetime) -> dict:
    """The private message for one comment: {'text': str} or {'reason': code, 'detail': str}.

    The echo of the comment is shortened until the message fits Meta's limit; a template that is too long on its
    own is refused.
    """
    limit = COMMENT_ECHO_MAX
    while True:
        result = render_template(definition['dm_text'], build_context(definition, comment, local_now, limit))
        if result['rendered'] is None:
            return {'reason': 'NOT_RENDERABLE', 'detail': describe_render_failure(result)}
        text = result['rendered'].strip()
        if dm_bytes(text) <= DM_MAX_BYTES:
            return {'text': text}
        if 'commento' not in result['placeholders'] or limit <= 20:
            return {'reason': 'DM_TOO_LONG', 'detail': REASONS['DM_TOO_LONG']}
        limit //= 2


def describe_render_failure(result: dict) -> str:
    parts = []
    if result['missing']:
        names = ', '.join('{{' + name + '}}' for name in result['missing'])
        parts.append(f'manca il dato per {names}')
    if result['unsupported']:
        parts.append('variabili sconosciute: ' + ', '.join('{{' + name + '}}' for name in result['unsupported']))
    if result['residual'] and not parts:
        parts.append('restano parentesi graffe {{ }} nel testo')
    return REASONS['NOT_RENDERABLE'][:-1] + ': ' + '; '.join(parts) + '.' if parts else REASONS['NOT_RENDERABLE']


def render_reply(definition: dict, variant: str, comment: dict, local_now: datetime) -> str | None:
    result = render_template(variant, build_context(definition, comment, local_now), REPLY_PLACEHOLDERS)
    text = (result['rendered'] or '').strip()
    return text if text and len(text) <= REPLY_MAX_CHARS else None


# --- rotation of the public replies --------------------------------------------------------------
def next_variant(variants: list[str], state: dict | None, rng=None) -> tuple[int, dict]:
    """The next public reply: a shuffled bag that is emptied before it is refilled, so every variant is used
    once per round and the first of a new round is never the one used last. ``state`` goes back in next time."""
    count = len(variants)
    if count == 0:
        raise ValueError('Nessuna variante di risposta pubblica')
    rng = rng or random.SystemRandom()
    state = state if isinstance(state, dict) else {}
    last = state.get('last') if isinstance(state.get('last'), int) else None
    bag = [i for i in (state.get('bag') or []) if isinstance(i, int) and 0 <= i < count]
    if not bag:
        bag = list(range(count))
        rng.shuffle(bag)
        if count > 1 and bag[0] == last:
            bag[0], bag[1] = bag[1], bag[0]
    chosen = bag.pop(0)
    return chosen, {'bag': bag, 'last': chosen}


# --- the definition the owner writes ---------------------------------------------------------------
def _one_line(value) -> str:
    return ' '.join(str(value or '').split())


def _multiline(value) -> str:
    text = str(value or '').replace('\r\n', '\n').replace('\r', '\n')
    return '\n'.join(line.rstrip() for line in text.split('\n')).strip()


def _lines(value, one_line: bool = True) -> list[str]:
    """A list typed one entry per line (or already a list), cleaned, without blanks or repeats."""
    items = value if isinstance(value, (list, tuple)) else str(value or '').split('\n')
    cleaned = [_one_line(item) if one_line else _multiline(item) for item in items]
    return list(dict.fromkeys(item for item in cleaned if item))


def parse_when(value, tz) -> str | None:
    """A date typed by the owner (local time unless it carries an offset) as UTC text, or None for "no limit"."""
    if value in (None, ''):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('Data non valida: usa il formato 2026-12-11T09:00') from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _sample_context(url: str, title: str) -> dict:
    return {'username': 'x' * USERNAME_MAX, 'commento': 'x' * 60, 'data': '31/12/2026', 'ora': '23:59',
            'link': url, 'titolo': title}


def validate_definition(raw, tz) -> tuple[dict, list[str], list[str]]:
    """What the owner typed -> (clean definition, problems that forbid saving, warnings that do not)."""
    data = raw if isinstance(raw, dict) else {}
    problems: list[str] = []
    warnings: list[str] = []
    out: dict = {}

    out['name'] = _one_line(data.get('name'))
    if not out['name']:
        problems.append("Dai un nome all'automazione.")
    elif len(out['name']) > NAME_MAX:
        problems.append(f'Il nome supera {NAME_MAX} caratteri.')

    out['media_id'] = _one_line(data.get('media_id'))
    try:
        validate_media_id(out['media_id'])
    except ValueError:
        problems.append('Scegli il post o il reel a cui rispondere.')
    out['media_label'] = _one_line(data.get('media_label'))[:LABEL_MAX]
    out['media_permalink'] = _one_line(data.get('media_permalink'))[:URL_MAX]
    if out['media_permalink'] and not out['media_permalink'].startswith('https://'):
        out['media_permalink'] = ''

    out['match_mode'] = str(data.get('match_mode') or 'ANY_TERM')
    if out['match_mode'] not in MATCH_MODES:
        problems.append('Scegli come confrontare i commenti.')
        out['match_mode'] = 'ANY_TERM'

    out['keywords'] = _lines(data.get('keywords'))
    if not out['keywords']:
        problems.append('Scrivi almeno una parola o frase che fa partire la risposta (una per riga).')
    if len(out['keywords']) > KEYWORDS_MAX:
        problems.append(f'Al massimo {KEYWORDS_MAX} parole o frasi.')
    seen: dict[str, str] = {}
    for word in out['keywords']:
        normalized = normalize_text(word)
        if len(word) > KEYWORD_MAX:
            problems.append(f'«{word[:20]}…» supera {KEYWORD_MAX} caratteri.')
        elif not normalized:
            problems.append(f'«{word}» non contiene lettere né numeri.')
        elif out['match_mode'] == 'CONTAINS_TEXT' and len(normalized) < CONTAINS_MIN:
            problems.append(f'«{word}» è troppo corta per «{MATCH_MODES["CONTAINS_TEXT"]}»: scatterebbe su quasi ogni commento.')
        elif normalized in seen:
            warnings.append(f'«{word}» e «{seen[normalized]}» per Instagram sono la stessa parola.')
        else:
            seen[normalized] = word

    url = _one_line(data.get('destination_url'))
    out['destination_url'] = url
    if url:
        bad = len(url) > URL_MAX or any(ch in url for ch in '{}<> "\'`\\')
        try:
            validate_public_https_url(url)
        except ValueError:
            bad = True
        if bad:
            problems.append('Il link deve essere un indirizzo https pubblico, senza spazi (esempio https://repertica.com/asta).')
    out['destination_title'] = _one_line(data.get('destination_title'))
    if len(out['destination_title']) > TITLE_MAX:
        problems.append(f'Il titolo del link supera {TITLE_MAX} caratteri.')

    out['dm_text'] = _multiline(data.get('dm_text'))
    if not out['dm_text']:
        problems.append('Scrivi il messaggio privato da inviare.')
    else:
        names = placeholders_in(out['dm_text'])
        unknown = [name for name in names if name not in DM_PLACEHOLDERS]
        if unknown:
            problems.append('Variabili sconosciute nel messaggio: ' + ', '.join('{{' + n + '}}' for n in unknown)
                            + '. Valide: ' + ', '.join('{{' + n + '}}' for n in DM_PLACEHOLDERS) + '.')
        if 'link' in names and not url:
            problems.append('Il messaggio usa {{link}} ma non hai indicato il link.')
        if 'titolo' in names and not out['destination_title']:
            problems.append('Il messaggio usa {{titolo}} ma non hai indicato il titolo del link.')
        if not unknown:
            sample = render_template(out['dm_text'], _sample_context(url or 'https://x', out['destination_title'] or 'x'))
            if sample['rendered'] is None and not any('{{' in p for p in problems):
                problems.append('Nel messaggio ci sono parentesi graffe {{ }} che non formano una variabile valida.')
            elif sample['rendered'] is not None and dm_bytes(sample['rendered']) > DM_MAX_BYTES:
                problems.append(f'Il messaggio, con i nomi e i testi inseriti, può superare {DM_MAX_BYTES} byte: accorcialo.')
        if url and 'link' not in names:
            warnings.append('Hai indicato un link ma il messaggio non lo contiene: scrivi {{link}} dove deve comparire.')

    out['reply_enabled'] = bool(data.get('reply_enabled'))
    out['reply_variants'] = _lines(data.get('reply_variants'))
    if out['reply_enabled'] and not out['reply_variants']:
        problems.append('La risposta pubblica è attiva ma non ha nessun testo: scrivine almeno uno (uno per riga).')
    if len(out['reply_variants']) > VARIANTS_MAX:
        problems.append(f'Al massimo {VARIANTS_MAX} varianti di risposta pubblica.')
    for variant in out['reply_variants']:
        names = placeholders_in(variant)
        bad = [name for name in names if name not in REPLY_PLACEHOLDERS]
        if len(variant) > REPLY_MAX_CHARS:
            problems.append(f'Una risposta pubblica supera {REPLY_MAX_CHARS} caratteri: «{variant[:20]}…».')
        elif bad:
            problems.append('Nelle risposte pubbliche si possono usare solo '
                            + ', '.join('{{' + n + '}}' for n in REPLY_PLACEHOLDERS) + f' (non {{{{{bad[0]}}}}}).')
        elif 'titolo' in names and not out['destination_title']:
            problems.append('Una risposta pubblica usa {{titolo}} ma non hai indicato il titolo del link.')
        elif render_template(variant, _sample_context(url or 'https://x', out['destination_title'] or 'x'), REPLY_PLACEHOLDERS)['rendered'] is None:
            problems.append(f'Una risposta pubblica ha parentesi graffe {{{{ }}}} che non formano una variabile valida: «{variant[:20]}…».')

    out['dedupe_mode'] = str(data.get('dedupe_mode') or 'ONCE_PER_USER')
    if out['dedupe_mode'] not in DEDUPE_MODES:
        problems.append('Scegli se rispondere una volta per persona o una volta per commento.')
        out['dedupe_mode'] = 'ONCE_PER_USER'

    try:
        out['starts_at'] = parse_when(data.get('starts_at'), tz)
        out['ends_at'] = parse_when(data.get('ends_at'), tz)
    except ValueError as exc:
        problems.append(str(exc))
        out['starts_at'] = out['ends_at'] = None
    if out['starts_at'] and out['ends_at'] and out['ends_at'] <= out['starts_at']:
        problems.append('La fine deve essere dopo l\'inizio.')
    out['include_existing'] = bool(data.get('include_existing'))
    return out, problems, warnings


def definition_digest(definition: dict) -> str:
    """A fingerprint of what the owner confirms when activating: change any of it and the confirmation no longer counts."""
    payload = {key: definition.get(key) for key in CONTENT_FIELDS}
    for key in ('reply_enabled', 'include_existing'):
        payload[key] = bool(payload[key])
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def activation_phrase(automation_id: str) -> str:
    return 'ATTIVO ' + automation_id[:6].upper()


def parse_instagram_time(value) -> datetime | None:
    """Instagram writes 2026-12-09T10:15:30+0000 (no colon in the offset). None when it is not a date."""
    if not value:
        return None
    text = str(value).strip().replace('Z', '+00:00')
    text = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def user_key(comment: dict) -> str | None:
    """Who wrote the comment, as a key that holds no name: Instagram's scoped id when Meta gives it, else the user name."""
    if comment.get('user_id'):
        raw = 'id:' + str(comment['user_id'])
    elif comment.get('username'):
        raw = 'un:' + str(comment['username']).strip().lower()
    else:
        return None
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]


def window_of(automation: dict, now: datetime) -> tuple[datetime, datetime | None]:
    """The comments an automation may answer: (not before, not after).

    Not before: the later of its start date and the moment it was activated, or 7 days earlier when the owner asked
    for the comments already there too (7 days is as far back as Meta lets a private reply go).
    """
    floor = parse_instagram_time(automation.get('activated_at')) or now
    if automation.get('include_existing'):
        floor -= REPLY_WINDOW
    starts = parse_instagram_time(automation.get('starts_at'))
    if starts:
        floor = max(floor, starts)
    return floor, parse_instagram_time(automation.get('ends_at'))


def display_status(automation: dict, now: datetime) -> str:
    """What the owner sees: draft, scheduled (active, not started yet), active, paused or ended."""
    status = automation.get('status')
    if status == 'draft':
        return 'draft'
    ends = parse_instagram_time(automation.get('ends_at'))
    if ends and ends <= now:
        return 'ended'
    if status == 'paused':
        return 'paused'
    starts = parse_instagram_time(automation.get('starts_at'))
    if starts and starts > now:
        return 'scheduled'
    return 'active'


# --- what a Meta failure means ---------------------------------------------------------------------
RATE_LIMIT_CODES = frozenset({4, 17, 32, 613})
TOKEN_CODES = frozenset({190, 102})
RETRY_DELAYS_MINUTES = (5, 15)       # after a server error: the second and third attempt
MAX_ATTEMPTS = 3
RATE_PAUSE_MINUTES = 15


def classify_failure(exc: BaseException) -> dict:
    """What to do with a message that Meta did not accept.

    kind: offline (never left this PC: nothing happened, try later), uncertain (may have been delivered: never try
    again by itself), rate (Meta asks to slow down), token (the access token is not accepted: nobody can send),
    server (Meta's own error: a few more tries), refused (Meta said no to this message: final).
    """
    if isinstance(exc, MetaNetworkError):
        return {'kind': 'offline' if exc.before_send else 'uncertain', 'message': str(exc)}
    status = getattr(exc, 'status', None)
    code = getattr(exc, 'code', None)
    message = str(exc)
    if status == 429 or code in RATE_LIMIT_CODES:
        return {'kind': 'rate', 'message': message}
    if status == 401 or code in TOKEN_CODES:
        return {'kind': 'token', 'message': message}
    if isinstance(status, int) and status >= 500:
        return {'kind': 'server', 'message': message}
    if status is None and code is None and not isinstance(exc, ValueError):
        return {'kind': 'uncertain', 'message': message}          # an answer we could not read: it did reach Meta
    return {'kind': 'refused', 'message': message, 'signature': (status, code, getattr(exc, 'subcode', None))}
