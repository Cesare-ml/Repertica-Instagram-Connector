"""Switching the Instagram chats on and off. Human-only: the owner runs it, logs in to Cloudflare in their browser,
and the Instagram token goes from their ``.env`` straight to Cloudflare's secret store (through standard input:
never on screen, never in a file, never on a command line).

The chats have their own Worker and database (inbox/), apart from the one that publishes: they hold other people's
private messages, and a fault there must never touch the publishing.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from functools import partial
from pathlib import Path
from urllib.request import Request, urlopen

from . import cloud_setup, inbox, paths
from .cloud_setup import _address, find_npx

# Reproducible activation, including Node 22.12–22.18 installations.
CHAT_WRANGLER = 'wrangler@4.165.0'
_wrangler = partial(cloud_setup._wrangler, wrangler=CHAT_WRANGLER)
_prepare_config = partial(cloud_setup._prepare_config, wrangler=CHAT_WRANGLER)

INBOX_DIR = paths.inbox_dir()
NAME = 'repertica-chats'
ON_PHRASE = 'ATTIVA CHAT'
OFF_PHRASE = 'SPEGNI CHAT'
SEND_PHRASE = 'ATTIVA INVIO'
SEND_OFF_PHRASE = 'SPEGNI INVIO'
PAGE_OFF = {'FB_PAGE_ID': 'spento', 'FB_PAGE_NAME': 'spento', 'FB_PAGE_TOKEN': 'spento'}


def page_secrets(messenger: dict, version: str, opener=urlopen) -> dict:
    """Validate the Page and its Conversations permission before changing any Cloudflare secret."""
    if messenger.get('disconnect') is True:
        return PAGE_OFF.copy()
    page_id = str(messenger.get('page_id') or '').strip()
    token = str(messenger.get('token') or '').strip()
    if not re.fullmatch(r'[0-9]{1,32}', page_id) or not re.fullmatch(r'[!-~]{16,4096}', token):
        raise ValueError('Controlla l’ID numerico e il token della Pagina Facebook.')

    def get(path: str) -> dict:
        request = Request(f'https://graph.facebook.com/{version}/{path}')
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
        try:
            with opener(request, timeout=30) as response:
                data = json.loads(response.read(100_000))
            if not isinstance(data, dict) or data.get('error'):
                raise ValueError()
            return data
        except (OSError, ValueError):
            raise ValueError('Messenger non risponde o ha negato l’accesso. Controlla la rete, il token della Pagina '
                             'e i permessi pages_messaging, pages_manage_metadata e pages_read_engagement.') from None

    page = get('me?fields=id,name')
    if str(page.get('id')) != page_id:
        raise ValueError('Il token appartiene a un’altra Pagina. Controlla l’ID.')
    if not isinstance(get(f'{page_id}/conversations?platform=messenger&fields=id&limit=1').get('data'), list):
        raise ValueError('Non riesco a leggere le chat della Pagina Facebook.')
    return {'FB_PAGE_ID': page_id, 'FB_PAGE_TOKEN': token, 'FB_PAGE_NAME': str(page.get('name') or '')[:160]}


def switch_on(service, *, say=print, ask=input, run=subprocess.run, sleep=time.sleep, which=shutil.which,
              factory=inbox.InboxClient, new_secret=None, messenger: dict | None = None) -> bool:
    new_secret = new_secret or secrets.token_urlsafe
    settings = service.settings
    if not (settings.meta_ready() and settings.expected_username):
        raise ValueError('Prima collega Instagram')
    npx = find_npx(which)
    if not npx:
        raise ValueError('Serve Node.js (nodejs.org): non lo trovo su questo PC')

    say('LE CHAT DI INSTAGRAM, LEGGIBILI DA TE E DAL TUO ASSISTENTE')
    say('')
    say(f'Account Instagram: @{settings.expected_username}')
    say('Cosa succede:')
    say(' 1. si apre il browser per entrare nel tuo Cloudflare (premi "Allow");')
    say(' 2. pubblico un servizio a parte, piano gratuito, con un suo database;')
    say(' 3. il token di Instagram viene salvato lì, tra i segreti di Cloudflare;')
    say(' 4. ogni 5 minuti le chat vengono copiate nel database (restano 90 giorni).')
    say('Sono messaggi di altre persone: stanno nel tuo Cloudflare e, se colleghi un assistente IA, le legge anche')
    say('il servizio che lo gestisce (per ChatGPT è OpenAI).')
    say('')
    if ask(f'Per procedere scrivi {ON_PHRASE} e premi Invio: ').strip() != ON_PHRASE:
        say('Annullato: non è cambiato nulla.')
        return False
    base = service.store.base
    previous = inbox.read_config(base) if inbox.enabled(base) else None
    send = _choose_sending(bool(previous and previous['send']), say, ask)
    page = {}
    if messenger is not None:
        if not previous:
            raise ValueError('Attiva prima le chat.')
        current = factory(previous['url'], previous['key']).status().get('messenger') or {}
        page = page_secrets(messenger, settings.graph_version)
        if current and page != PAGE_OFF and current.get('page_id') != page['FB_PAGE_ID']:
            raise ValueError('Scollega la Pagina attuale prima di collegarne un’altra.')

    paths.prepare_inbox_dir(INBOX_DIR)
    _wrangler(run, npx, ['login'], 'l\'accesso a Cloudflare', INBOX_DIR)
    database, config = _prepare_config(run, npx, settings.account, INBOX_DIR, NAME)
    _wrangler(run, npx, ['d1', 'execute', database, '--remote', '--yes', '--file', 'schema.sql', *config],
              'la preparazione del database', INBOX_DIR)
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / 'deploy.ndjson'
        _wrangler(run, npx, ['deploy', *config], 'la pubblicazione del programma', INBOX_DIR,
                  env={**os.environ, 'WRANGLER_OUTPUT_FILE_PATH': str(output)})
        url = _address(output)
    if not url:
        url = ask('Incolla qui l\'indirizzo che finisce con .workers.dev mostrato sopra: ').strip()
    if page and previous['url'].rstrip('/') != url.rstrip('/'):
        raise ValueError('Il servizio è diverso da quello collegato. Verifica l’account Cloudflare.')

    # Switching on again (an update, a new token) keeps the same secrets: connected assistants stay connected.
    key = previous['key'] if previous else new_secret(32)
    password = previous['password'] if previous else new_secret(24)
    values = {
        'INBOX_KEY': key, 'INBOX_PASSWORD': password, 'IG_ACCESS_TOKEN': settings.access_token,
        'IG_USER_ID': settings.ig_user_id, 'IG_EXPECTED_USERNAME': settings.expected_username,
        'IG_API_MODE': settings.api_mode, 'IG_GRAPH_VERSION': settings.graph_version, 'TIMEZONE': settings.timezone,
        'INBOX_SEND': 'on' if send else 'off',
        **page,
    }
    _wrangler(run, npx, ['secret', 'bulk', *config], 'il salvataggio delle chiavi', INBOX_DIR,
              input=json.dumps(values), text=True, encoding='utf-8')

    say('Controllo che il servizio veda il tuo account...')
    client = factory(url, key)
    for attempt in range(12):
        try:
            checked = client.check()
            account = checked['account']
            if page and checked.get('messenger_page') != (None if page == PAGE_OFF else page['FB_PAGE_ID']):
                raise inbox.InboxError('La configurazione di Messenger non è ancora aggiornata.')
            break
        except inbox.InboxError as exc:             # a new address takes a little to answer
            if attempt == 11:
                raise ValueError(f'Il servizio delle chat non risponde come previsto: {exc}') from exc
            sleep(5)
    if account.lower() != settings.expected_username.lower():
        raise ValueError(f'Il servizio vede l\'account @{account} invece di @{settings.expected_username}: non attivo nulla.')

    inbox.write_config(base, url, key, password, send)
    if page == PAGE_OFF:
        client.clear_messenger()
        say('Messenger scollegato. Le copie delle chat della Pagina sono state cancellate.')
    elif page:
        say('Pagina Messenger collegata.')
    active = client.start()
    if send and active.get('review_only'):
        say('La modalità Solo bozze blocca l’invio diretto degli assistenti.')
    elif send:
        say('Invio acceso. Perché un assistente possa usarlo, scollega il connettore e ricollegalo: la pagina che si')
        say('apre deve dire che può inviare risposte.')
    say('Leggo le chat per la prima volta...')
    try:
        found = client.sync()
    except inbox.InboxError as exc:
        say(f'Attivato, ma la prima lettura non è riuscita ({exc}). Riprova da solo entro 5 minuti.')
        return True
    if (found.get('messenger') or {}).get('error'):
        say(f'Messenger ha rifiutato la lettura. {found["messenger"]["error"]}')
    if found.get('error'):
        say(f'Attivato, ma Instagram ha rifiutato la lettura: {found["error"]}')
    else:
        say(f'Fatto: {found["counts"]["all"]} chat lette' + ('.' if found.get('complete') else
                                                              ', le altre arrivano nei prossimi minuti.'))
    return True


def _choose_sending(on: bool, say, ask) -> bool:
    """Sending stays as it was unless the owner types the phrase that changes it (the app's button types neither)."""
    say('')
    if on:
        say('L\'invio delle risposte è ACCESO.')
        return ask(f'Per spegnerlo scrivi {SEND_OFF_PHRASE}; per lasciarlo acceso premi Invio: ').strip() != SEND_OFF_PHRASE
    say('INVIO DELLE RISPOSTE: spento. Acceso, un assistente che colleghi può inviare messaggi a tuo nome, solo in')
    say('chat esistenti ed entro 24 ore dal loro ultimo messaggio. Un messaggio inviato non si ritira.')
    say('Si accende solo dal terminale.')
    return ask(f'Per accenderlo scrivi {SEND_PHRASE}; altrimenti premi Invio: ').strip() == SEND_PHRASE


def show_access(service, say=print) -> None:
    """What the owner needs to sign an assistant in. Only for their own terminal: never the app's log."""
    config = inbox.read_config(service.store.base)
    say(f'\nPer collegare un assistente IA (ChatGPT, Claude), aggiungi un connettore personalizzato con:\n'
        f'  indirizzo: {config["url"]}/mcp\n'
        f'  codice di accesso: {config["password"]}\n'
        'Il codice è come una password: scrivilo solo nella pagina che si apre, mai in una chat.')


def switch_off(service, *, say=print, ask=input, run=subprocess.run, which=shutil.which,
               factory=inbox.InboxClient) -> bool:
    """Forget every stored chat, unsign the assistants and take the Instagram token out of the service."""
    base = service.store.base
    if not inbox.enabled(base):
        say('Le chat non sono attive.')
        return False
    npx = find_npx(which)
    if not npx:
        raise ValueError('Serve Node.js (nodejs.org): non lo trovo su questo PC')
    say('Le chat copiate vengono cancellate, gli assistenti scollegati e il token tolto dal servizio.')
    say('Le etichette e le note si perdono. Su Instagram non cambia nulla.')
    if ask(f'Per procedere scrivi {OFF_PHRASE} e premi Invio: ').strip() != OFF_PHRASE:
        say('Annullato: non è cambiato nulla.')
        return False
    try:
        inbox.client_for(base, factory).wipe()
    except inbox.InboxError as exc:
        raise ValueError(f'Il servizio delle chat non risponde, quindi resta attivo: {exc}') from exc
    paths.prepare_inbox_dir(INBOX_DIR)
    database, config = _prepare_config(run, npx, service.settings.account, INBOX_DIR, NAME)
    # Overwritten rather than deleted: with these values nothing can be read and nobody can sign in.
    blank = {name: 'spento' for name in ('IG_ACCESS_TOKEN', 'INBOX_PASSWORD', 'INBOX_KEY', 'INBOX_SEND', *PAGE_OFF)}
    _wrangler(run, npx, ['secret', 'bulk', *config], 'la rimozione delle chiavi', INBOX_DIR,
              input=json.dumps(blank), text=True, encoding='utf-8')
    inbox.config_path(base).unlink()
    say(f'Fatto. Il programma «{database}» resta nel tuo Cloudflare, vuoto: puoi eliminarlo dal pannello.')
    return True
