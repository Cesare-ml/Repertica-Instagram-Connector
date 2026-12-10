"""Other Instagram accounts of the same owner.

The first account is the one in the project's ``.env``, with its data folder, as always. Every other account is a
separate world in ``<data folder>/accounts/<name>/``: its own posts, queue, approvals, automations, numbers and
cloud, plus its own Instagram connection in ``account.env``. Nothing is shared between accounts except the image
hosting and general settings, so a post of one can never go out on another.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import replace
from pathlib import Path

from .meta import MetaAPI, MetaError
from .settings import Settings

ACCOUNT_FILE = 'account.env'
ACCOUNT_NAME = re.compile(r'(?!.*\.\.)[a-z0-9_](?:[a-z0-9._]{0,28}[a-z0-9_])?\Z')
STAGING = '.nuovo'


def account_name(text: str) -> str:
    name = str(text or '').strip().lstrip('@').lower()
    if not ACCOUNT_NAME.fullmatch(name):
        raise ValueError('Nome account non valido: scrivi lo username Instagram, per esempio @secondo.account')
    return name


def main_data_dir(settings: Settings) -> Path:
    return settings.data_dir.parent.parent if settings.account else settings.data_dir


def folder_of(main_data: Path, name: str) -> Path:
    return main_data / 'accounts' / account_name(name)


def list_accounts(main_data: Path) -> list[str]:
    """The other accounts that are connected, alphabetically."""
    try:
        folders = sorted((main_data / 'accounts').iterdir())
    except OSError:
        return []
    return [f.name for f in folders if ACCOUNT_NAME.fullmatch(f.name) and (f / ACCOUNT_FILE).is_file()]


def _values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip().strip('"\'')
    return values


def settings_for(main: Settings, name: str) -> Settings:
    """The settings of another account. The Instagram connection comes ONLY from its own file: if something is
    missing there it stays empty, it is never borrowed from the main account."""
    if main.account:
        raise ValueError('Parti dalle impostazioni dell\'account principale')
    folder = folder_of(main.data_dir, name)
    if not (folder / ACCOUNT_FILE).is_file():
        raise ValueError(f'L\'account @{account_name(name)} non è collegato (scripts\\Aggiungi-account.cmd)')
    values = _values(folder / ACCOUNT_FILE)
    return replace(main, data_dir=folder, account=account_name(name),
                   access_token=values.get('IG_ACCESS_TOKEN', ''), ig_user_id=values.get('IG_USER_ID', ''),
                   expected_username=values.get('IG_EXPECTED_USERNAME', ''),
                   api_mode='unified' if values.get('IG_API_MODE') == 'unified' else 'instagram')


def add_account(main: Settings, *, ask, ask_secret, say, api_factory=MetaAPI) -> str:
    """Interactive (human-only): connect one more account. Returns its name."""
    from .onboarding import _atomic_save, _discover_account, connect_instagram, record_connection

    say('Aggiungi un altro account Instagram (Business o Creator).')
    say('Prima, nelle impostazioni di Meta Business, assegna quell\'account allo stesso utente di sistema che usi già.')
    name = account_name(ask('Username dell\'account da aggiungere (es. @secondo.account): '))
    if name == main.expected_username.lower():
        raise ValueError(f'@{name} è già l\'account principale')
    if name in list_accounts(main.data_dir):
        raise ValueError(f'@{name} è già collegato')

    folder = folder_of(main.data_dir, name)
    staging = main.data_dir / 'accounts' / STAGING
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        found = None
        if main.api_mode == 'unified' and main.access_token:
            # The same system user often sees the new account already: then there is nothing to paste.
            try:
                found = _discover_account(main, main.access_token, name, api_factory)
            except (MetaError, ValueError):
                say('Il token che usi già non vede quell\'account: te ne chiedo uno.')
        if found:
            mode, user_id, handle, kind = found
            if handle.lower() != name or kind in ('PERSONAL', 'CONSUMER'):
                raise ValueError('Meta ha restituito un account diverso o non professionale: nessun salvataggio')
            say(f'Il token che usi già vede @{handle}.')
            if ask(f'Per collegarlo digita esattamente COLLEGA @{handle}: ').strip() != f'COLLEGA @{handle}':
                raise ValueError('Conferma non ricevuta: nulla è stato salvato')
            _atomic_save(staging / ACCOUNT_FILE, f'IG_ACCESS_TOKEN={main.access_token}\nIG_USER_ID={user_id}\n'
                                                 f'IG_EXPECTED_USERNAME={handle}\nIG_API_MODE={mode}\n')
            result = None
        else:
            asked = []

            def ask_once(question):
                if not asked:                    # the wizard asks the username first: already answered
                    asked.append(question)
                    return name
                return ask(question)

            blank = replace(main, access_token='', ig_user_id='', expected_username='', data_dir=staging)
            result = connect_instagram(blank, staging / ACCOUNT_FILE, ask=ask_once, ask_secret=ask_secret,
                                       say=say, api_factory=api_factory)
        folder.parent.mkdir(parents=True, exist_ok=True)
        if folder.exists():                      # left over from an earlier attempt: keep whatever posts it has
            shutil.move(str(staging / ACCOUNT_FILE), str(folder / ACCOUNT_FILE))
        else:
            staging.rename(folder)
        if result:
            record_connection(settings_for(main, name), result)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    say(f'Fatto: @{name} è collegato. Nell\'app scegli l\'account in basso a sinistra.')
    return name


def service_for(like, settings: Settings, **extra):
    """Another account's engine, talking to the outside world the same way ``like`` does."""
    return type(like)(settings, meta_factory=like.meta_factory, r2_factory=like.r2_factory,
                      cloud_factory=like.cloud_factory, **extra)


def run_others(main_service) -> dict[str, list]:
    """The periodic run for every other account. One that fails writes it in its own log and the next goes on."""
    main = main_service.settings
    done = {}
    for name in list_accounts(main.data_dir):
        other = None
        try:
            other = service_for(main_service, settings_for(main, name), notifier=main_service.notifier,
                                env_path=folder_of(main.data_dir, name) / ACCOUNT_FILE)
            done[name] = other.run_due()
        except Exception as exc:                     # noqa: BLE001 - one account must never stop the others
            if other is not None:
                other.log_failure(exc)
            else:
                main_service.log_failure(RuntimeError(f'Account @{name}: {exc}'))
    return done


def choose_account(main: Settings, *, ask, say) -> Settings:
    """For the cloud scripts: which account? Only asks when there is more than one."""
    others = list_accounts(main.data_dir)
    if not others:
        return main
    names = [main.expected_username or 'principale', *others]
    say('Per quale account?')
    for number, name in enumerate(names, 1):
        say(f'  {number}. @{name}')
    answer = ask('Scrivi il numero e premi Invio: ').strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(names):
        raise ValueError('Numero non valido: non è cambiato nulla')
    return main if answer == '1' else settings_for(main, others[int(answer) - 2])
