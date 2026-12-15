"""The PC's side of the Instagram chats (inbox/ holds the Cloudflare Worker that reads them).

No chat is kept on the computer: the app asks the cloud each time it shows one. The connection lives in
``<data folder>/inbox.json`` and holds two secrets: the key of this computer and the access code the owner types to
sign an AI assistant in. The daily backup does not copy it.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__
from .validate import validate_public_https_url

CONFIG_FILE = 'inbox.json'
PROTOCOL = 1


class InboxError(ValueError):
    """The chats could not be read. The message is a sentence for the owner."""


class InboxClient:
    def __init__(self, url: str, key: str, opener=None):
        self.url = validate_public_https_url(url).rstrip('/')
        if len(key) < 32:
            raise InboxError('La chiave delle chat non è valida')
        self.key = key
        self.opener = opener or urlopen

    def _call(self, path: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        request = Request(self.url + path, data=data, method='GET' if data is None else 'POST', headers={
            'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json', 'Accept': 'application/json',
            'User-Agent': f'repertica-instagram/{__version__}',
        })
        try:
            with self.opener(request, timeout=120) as response:
                answer = json.loads(response.read(5_000_000).decode('utf-8'))
        except HTTPError as exc:
            try:
                detail = str(json.loads(exc.read(4000).decode('utf-8')).get('error', ''))[:300]
            except Exception:                                           # noqa: BLE001 - only the wording
                detail = ''
            raise InboxError(f'Il servizio delle chat ha risposto HTTP {exc.code}{": " + detail if detail else ""}') from None
        except (URLError, OSError, ValueError) as exc:
            raise InboxError('Il servizio delle chat non è raggiungibile: controlla la connessione a internet') from exc
        if not isinstance(answer, dict) or answer.get('protocol') != PROTOCOL:
            raise InboxError('Il servizio delle chat parla una versione diversa: va aggiornato')
        return answer

    def check(self) -> dict:
        return self._call('/v1/check')

    def status(self) -> dict:
        return self._call('/v1/status')

    def chats(self, filter_name: str = 'to_reply', offset: int = 0, limit: int = 30, each: int = 3,
              channel: str = 'all') -> dict:
        return self._call('/v1/chats', {'filter': filter_name, 'offset': offset, 'limit': limit, 'each': each,
                                        'channel': channel})

    def reply_settings(self, instructions: str, revision: str, review_only: bool) -> dict:
        return self._call('/v1/reply-settings', {'instructions': instructions, 'revision': revision,
                                                 'review_only': review_only})['settings']

    def draft(self, chat_id: str, last_message_id: str, revision: str, draft_id: str, text: str) -> dict:
        return self._call('/v1/draft', {'chat_id': chat_id, 'last_message_id': last_message_id,
                                       'revision': revision, 'draft_id': draft_id, 'text': text})

    def discard(self, chat_id: str, draft_id: str, regenerate: bool) -> dict:
        return self._call('/v1/discard', {'chat_id': chat_id, 'draft_id': draft_id, 'regenerate': regenerate})

    def send_draft(self, chat_id: str, last_message_id: str, revision: str, draft_id: str, text: str) -> dict:
        try:
            return self._call('/v1/send-draft', {'chat_id': chat_id, 'last_message_id': last_message_id,
                                                 'revision': revision, 'draft_id': draft_id, 'text': text})
        except InboxError as exc:
            raise InboxError(f'{exc} Controlla la conversazione nell’app originale prima di riprovare.') from None

    def clear_messenger(self) -> dict:
        return self._call('/v1/clear-messenger', {})

    def chat(self, chat_id: str) -> dict:
        return self._call('/v1/chat', {'id': chat_id})['chat']

    def mark(self, chat_id: str, **changes) -> dict:
        return self._call('/v1/mark', {'id': chat_id, **changes})['chat']

    def sync(self) -> dict:
        return self._call('/v1/sync', {})

    def disconnect_assistants(self) -> dict:
        return self._call('/v1/revoke', {})

    def start(self) -> dict:
        return self._call('/v1/start', {})

    def wipe(self) -> dict:
        return self._call('/v1/wipe', {})


def config_path(base: Path) -> Path:
    return Path(base) / CONFIG_FILE


def enabled(base: Path) -> bool:
    return config_path(base).exists()


def read_config(base: Path) -> dict:
    try:
        value = json.loads(config_path(base).read_text(encoding='utf-8'))
        return {'url': str(value['url']), 'key': str(value['key']), 'password': str(value['password']),
                'send': value.get('send') is True}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InboxError(f'Il file del collegamento alle chat ({CONFIG_FILE}) è illeggibile: ripeti l\'attivazione') from exc


def write_config(base: Path, url: str, key: str, password: str, send: bool = False) -> None:
    path = config_path(base)
    temporary = path.with_suffix('.tmp')
    value = {'url': url, 'key': key, 'password': password, 'send': send}
    temporary.write_text(json.dumps(value), encoding='utf-8')
    temporary.replace(path)


def client_for(base: Path, factory=InboxClient):
    if not enabled(base):
        raise InboxError('Le chat non sono attive: attivale dalla schermata Chat')
    found = read_config(base)
    return factory(found['url'], found['key'])
