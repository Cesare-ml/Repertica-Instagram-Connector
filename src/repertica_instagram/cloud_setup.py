"""Switching cloud publishing on and off. Human-only: the owner runs it, logs in to Cloudflare in their browser,
and the Instagram token goes from their ``.env`` straight to Cloudflare's secret store (through standard input:
never on screen, never in a file, never on a command line).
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import cloud, paths

CLOUD_DIR = paths.cloud_dir()
WRANGLER = 'wrangler@4'         # Cloudflare's official tool, fetched by npx the first time
ON_PHRASE = 'ATTIVA CLOUD'
OFF_PHRASE = 'SPEGNI CLOUD'
QUIET_BEFORE = timedelta(minutes=15)


def find_npx(which=shutil.which, system: str = os.name) -> str | None:
    """On Windows only ``npx.cmd`` can be run: the file called just ``npx`` next to it is a Linux script, and
    Python 3.12 picks that one first."""
    return which('npx.cmd') if system == 'nt' else which('npx')


def _wrangler(run, npx: str, args: list[str], what: str, folder: Path | None = None, *, wrangler=WRANGLER, **options):
    try:
        result = run([npx, '--yes', wrangler, *args], cwd=str(folder or CLOUD_DIR), **options)
    except OSError as exc:
        raise ValueError(f'Non è riuscito: {what}. Windows non ha potuto avviare Node.js ({exc}). '
                         'Nulla è cambiato sul PC.') from exc
    if result.returncode != 0:
        raise ValueError(f'Non è riuscito: {what}. Leggi il messaggio di Cloudflare qui sopra. '
                         'Nulla è cambiato sul PC: puoi ripetere l\'attivazione.')


def _cloud_names(account: str, base: str = 'repertica-instagram') -> tuple[str, str]:
    """(name of the Worker and of its database, wrangler config file) for an account."""
    if not account:
        return base, 'wrangler.toml'
    slug = re.sub(r'[^a-z0-9]+', '-', account.lower()).strip('-')
    return f'{base}-{slug}'[:60].rstrip('-'), f'wrangler.{slug}.toml'


def _database_id(run, npx: str, name: str, folder: Path | None = None, *, wrangler=WRANGLER) -> str | None:
    result = run([npx, '--yes', wrangler, 'd1', 'list', '--json'], cwd=str(folder or CLOUD_DIR), capture_output=True,
                 text=True, encoding='utf-8')
    if result.returncode != 0:
        raise ValueError('Non riesco a leggere i database di Cloudflare. Nulla è cambiato sul PC.')
    text = result.stdout or ''
    try:
        rows = json.loads(text[text.index('['):text.rindex(']') + 1])
    except ValueError:
        raise ValueError('Cloudflare ha risposto in modo inatteso alla richiesta dei database. Nulla è cambiato.') from None
    return next((str(row.get('uuid')) for row in rows if row.get('name') == name), None)


def _prepare_config(run, npx: str, account: str, folder: Path | None = None,
                    base: str = 'repertica-instagram', *, wrangler=WRANGLER) -> tuple[str, list[str]]:
    """Each account has its own Worker and database, found by name in the owner's Cloudflare, or made the first
    time. Returns (database name, extra wrangler arguments)."""
    folder = folder or CLOUD_DIR
    name, config = _cloud_names(account, base)
    config = config if account else 'wrangler.local.toml'
    database = _database_id(run, npx, name, folder, wrangler=wrangler)
    if not database:
        _wrangler(run, npx, ['d1', 'create', name], 'la creazione del database per questo account', folder, wrangler=wrangler)
        database = _database_id(run, npx, name, folder, wrangler=wrangler)
    if not database or not re.fullmatch(r'[0-9a-f-]{36}', database):
        raise ValueError('Il database per questo account non risulta creato. Nulla è cambiato sul PC.')
    template = (folder / 'wrangler.toml').read_text(encoding='utf-8')
    text = re.sub(r'(?m)^name = ".*"$', f'name = "{name}"', template)
    text = re.sub(r'(?m)^database_name = ".*"$', f'database_name = "{name}"', text)
    text = re.sub(r'(?m)^database_id = ".*"$', f'database_id = "{database}"', text)
    (folder / config).write_text(text, encoding='utf-8')
    return name, ['--config', config]


def _address(output: Path) -> str | None:
    """The address Cloudflare gave the program, from wrangler's machine-readable log."""
    try:
        lines = output.read_text(encoding='utf-8').splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') == 'deploy':
            for target in entry.get('targets') or []:
                words = str(target).split()
                if words and words[0].endswith('.workers.dev'):
                    return words[0] if words[0].startswith('https://') else 'https://' + words[0]
    return None


def switch_on(service, *, say=print, ask=input, run=subprocess.run, sleep=time.sleep, which=shutil.which,
              new_key=lambda: secrets.token_urlsafe(32), now=None) -> bool:
    settings = service.settings
    now = now or datetime.now(timezone.utc)
    if not (settings.meta_ready() and settings.expected_username):
        raise ValueError('Prima collega Instagram (scripts\\Collega-Instagram.cmd)')
    if not settings.r2_ready():
        raise ValueError('Prima collega l\'hosting delle immagini (scripts\\Collega-R2.cmd)')
    npx = find_npx(which)
    if not npx:
        raise ValueError('Serve Node.js (nodejs.org): non lo trovo su questo PC')
    if not service.cloud_enabled():
        # A post that the PC is about to publish must not change hands at that very moment.
        if service.store.job_counts().get('running') or service.store.scheduled_before((now + QUIET_BEFORE).isoformat()):
            raise ValueError('C\'è un post che deve uscire entro 15 minuti: aspetta che sia pubblicato, poi ripeti.')

    say('ATTIVAZIONE DELLA PUBBLICAZIONE NEL CLOUD')
    say('')
    say(f'Account Instagram: @{settings.expected_username}')
    say('Cosa succede:')
    say(' 1. si apre il browser per entrare nel tuo Cloudflare (premi "Allow");')
    say(' 2. pubblico il programma nel tuo Cloudflare, piano gratuito;')
    say(' 3. il token di Instagram viene salvato lì, tra i segreti di Cloudflare;')
    say(' 4. i post in coda e le automazioni attive vengono copiati nel cloud.')
    say('Da quel momento pubblica il cloud, anche a PC spento, e il PC non pubblica più da solo.')
    say('La prima volta viene scaricato "wrangler", lo strumento ufficiale di Cloudflare.')
    say('')
    if ask(f'Per procedere scrivi {ON_PHRASE} e premi Invio: ').strip() != ON_PHRASE:
        say('Annullato: non è cambiato nulla.')
        return False

    paths.prepare_cloud_dir(CLOUD_DIR)
    _wrangler(run, npx, ['login'], 'l\'accesso a Cloudflare')
    database, config = _prepare_config(run, npx, settings.account)
    _wrangler(run, npx, ['d1', 'execute', database, '--remote', '--yes', '--file', 'schema.sql', *config],
              'la preparazione del database')
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / 'deploy.ndjson'
        _wrangler(run, npx, ['deploy', *config], 'la pubblicazione del programma',
                  env={**os.environ, 'WRANGLER_OUTPUT_FILE_PATH': str(output)})
        url = _address(output)
    if not url:
        url = ask('Incolla qui l\'indirizzo che finisce con .workers.dev mostrato sopra: ').strip()

    key = new_key()
    secret_values = {
        'CLOUD_KEY': key, 'IG_ACCESS_TOKEN': settings.access_token, 'IG_USER_ID': settings.ig_user_id,
        'IG_EXPECTED_USERNAME': settings.expected_username, 'IG_API_MODE': settings.api_mode,
        'IG_GRAPH_VERSION': settings.graph_version, 'TIMEZONE': settings.timezone,
    }
    _wrangler(run, npx, ['secret', 'bulk', *config], 'il salvataggio delle chiavi',
              input=json.dumps(secret_values), text=True, encoding='utf-8')

    say('Controllo che il cloud veda il tuo account...')
    client = service.cloud_factory(url, key)
    for attempt in range(12):
        try:
            account = client.check()['account']
            break
        except cloud.CloudError as exc:          # a new address takes a little to answer
            if attempt == 11:
                raise ValueError(f'Il cloud non risponde come previsto: {exc}. Il PC continua a pubblicare come prima.') from exc
            sleep(5)
    if account.lower() != settings.expected_username.lower():
        raise ValueError(f'Il cloud vede l\'account @{account} invece di @{settings.expected_username}: non attivo nulla.')

    # A second computer, with another archive, would cancel whatever the first one queued as soon as it synced.
    foreign = [row for row in client.status().get('jobs') or []
               if row['status'] in ('scheduled', 'running') and service.store.job(row['id']) is None]
    if foreign:
        raise ValueError(f'Il cloud ha già in coda {len(foreign)} post di un altro computer: qui non attivo nulla, '
                         'quei post escono come previsto. Sul computer che li ha, rilancia Attiva-Cloud per ricollegarlo.')

    cloud.write_config(service.store.base, url, key)
    say(f'Collegato a @{account}. Copio i post in coda (può volerci qualche minuto)...')
    link = cloud.CloudLink(service)
    try:
        while True:
            outcome = link.sync()
            if outcome['problem'] or not outcome['waiting_upload']:
                break
            say(f'  ancora {outcome["waiting_upload"]} post da copiare...')
        link.sync_automations()
    except cloud.CloudError as exc:
        outcome = {'problem': str(exc), 'waiting_upload': 1}
    if outcome['problem']:
        say(f'Il cloud è attivo ma non ho finito di copiare: {outcome["problem"]}')
        say('Lascia il PC acceso: riprova da solo ogni 5 minuti.')
    else:
        say('Fatto. Da adesso puoi spegnere il PC: pubblica il cloud.')
    return True


def switch_off(service, *, say=print, ask=input) -> bool:
    """Back to publishing from the PC. The cloud is emptied first, so nothing can go out twice."""
    if not service.cloud_enabled():
        say('Il cloud non è attivo: pubblica già il PC.')
        return False
    say('Il cloud smette di pubblicare e di rispondere ai commenti; torna a farlo il PC (deve restare acceso).')
    if ask(f'Per procedere scrivi {OFF_PHRASE} e premi Invio: ').strip() != OFF_PHRASE:
        say('Annullato: non è cambiato nulla.')
        return False
    link = cloud.CloudLink(service)
    try:
        link.sync_automations()
        with cloud.locked(service.store.base):
            report = link.client.sync([], [])
            if any(row['status'] == 'running' for row in report.get('jobs') or []):
                raise ValueError('Il cloud sta pubblicando proprio adesso: ripeti tra due minuti.')
            link._apply(report, {}, datetime.now(timezone.utc))
            state = cloud.read_state(service.store.base)
            if state.get('automations_sent'):
                answer = link.client.automations({'automations': [], 'since': state.get('events_cursor') or [0, 0]})
                for row in answer.get('events') or []:
                    service.automations.mirror_event(row)
            cloud.config_path(service.store.base).unlink()
            (service.store.base / cloud.STATE_FILE).unlink(missing_ok=True)
    except cloud.CloudError as exc:
        raise ValueError(f'Il cloud non risponde, quindi resta attivo: {exc}') from exc
    say('Fatto: pubblica di nuovo il PC.')
    return True
