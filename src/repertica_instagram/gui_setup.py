"""The "Collegamenti" screen of the app: everything that used to need a terminal window.

It reuses the same wizards as the command line, answering their questions with what the owner typed in the app, so
every check stays: the token must open the very account named, the image hosting is saved only after a real upload,
the cloud is switched on only after it sees the right account. Secrets travel from the form to the local files and
are never sent back to the window.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

from . import accounts, cloud, cloud_setup, paths, updates
from .onboarding import connect_instagram, connect_r2, project_env_path, read_token_status, record_connection
from .settings import Settings

TASK_NAME = 'Repertica Instagram Publisher'
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0     # no black window flashing up
LOG_LINES = 60


def _env_values(path: Path) -> dict[str, str]:
    try:
        return accounts._values(path)
    except OSError:
        return {}


def with_saved(settings: Settings, env_path: Path) -> Settings:
    """The settings after a wizard has written the project's .env (which is read only once, at start)."""
    v = _env_values(env_path)
    return replace(
        settings,
        access_token=v.get('IG_ACCESS_TOKEN', settings.access_token), ig_user_id=v.get('IG_USER_ID', settings.ig_user_id),
        expected_username=v.get('IG_EXPECTED_USERNAME', settings.expected_username),
        api_mode=v.get('IG_API_MODE', settings.api_mode) or settings.api_mode,
        r2_account_id=v.get('R2_ACCOUNT_ID', settings.r2_account_id), r2_bucket=v.get('R2_BUCKET', settings.r2_bucket),
        r2_access_key_id=v.get('R2_ACCESS_KEY_ID', settings.r2_access_key_id),
        r2_secret_key=v.get('R2_SECRET_ACCESS_KEY', settings.r2_secret_key),
        r2_public_base_url=v.get('R2_PUBLIC_BASE_URL', settings.r2_public_base_url).rstrip('/'),
    )


def _text(value, label: str, limit: int = 4096) -> str:
    text = str(value or '').strip()
    if len(text) > limit or any(c in text for c in '\r\n\x00'):
        raise ValueError(f'{label}: valore non valido')
    return text


class Job:
    """A long piece of work (the cloud) running beside the window, which asks how it is going."""

    def __init__(self, kind: str):
        self.kind = kind
        self.lines: list[str] = []
        self.done = False
        self.ok = False

    def say(self, text: str):
        if str(text).strip():
            self.lines = (self.lines + [str(text)])[-LOG_LINES:]

    def view(self) -> dict:
        return {'kind': self.kind, 'lines': list(self.lines), 'done': self.done, 'ok': self.ok}


class SetupMixin:
    """Methods of the bridge for the connections. ``self.service`` / ``self._main`` come from Bridge."""

    env_path: Path | None = None                    # tests point this at a scratch file
    system_run = staticmethod(subprocess.run)
    meta_api = None                                 # tests: the stand-in for Meta while connecting
    r2_wizard = {}                                  # tests: stand-ins for the hosting round trip
    which = None
    job: Job | None = None
    update_opener = None                            # tests: the stand-in for GitHub
    open_installer = staticmethod(updates.open_installer)
    downloads: Path | None = None

    def _env(self) -> Path:
        return Path(self.env_path) if self.env_path else project_env_path()

    def _reload_main(self, settings: Settings):
        viewing = self.service.settings.account if self.service is not self._main else ''
        self._main = accounts.service_for(self._main, settings)
        self.service = self._main if not viewing else accounts.service_for(self._main, accounts.settings_for(settings, viewing))

    def _wizard(self, answers: list[tuple[str, str]]):
        """Answers a terminal wizard's questions: the first (text it contains, answer) that matches."""
        def ask(question: str) -> str:
            for marker, answer in answers:
                if marker in question:
                    if marker == 'COLLEGA @':            # the button the owner pressed is this confirmation
                        return question[question.index('COLLEGA @'):].rstrip(': ')
                    return answer
            raise ValueError('Domanda inattesa durante il collegamento')
        return ask

    # --- how things stand --------------------------------------------------------------
    def do_setup(self) -> dict:
        settings = self.service.settings
        token = read_token_status(settings)
        return {
            'account_id': settings.account if self.service is not self._main else '',
            'instagram': {'connected': settings.meta_ready(), 'username': settings.expected_username or None,
                          'expires_at': token.get('expires_at') or None, 'no_expiry': bool(token.get('no_expiry'))},
            'hosting': {'ready': settings.r2_ready(), 'bucket': settings.r2_bucket or None,
                        'public_url': settings.r2_public_base_url or None},
            'scheduler': {'installed': self._scheduler_installed()},
            'cloud': {'active': self.service.cloud_enabled(), 'node': bool(cloud_setup.find_npx(self.which) if self.which
                                                                            else cloud_setup.find_npx())},
            'windows': os.name == 'nt',
            'job': self.job.view() if self.job else None,
        }

    # --- Instagram ---------------------------------------------------------------------
    def do_connect_instagram(self, username: str, token: str, expires: str = '') -> dict:
        """Connect (or renew the token of) the account on screen."""
        handle = _text(username, 'Username', 40).lstrip('@')
        secret = _text(token, 'Token')
        main = self._main.settings
        viewing = self.service is not self._main
        env = (accounts.folder_of(main.data_dir, self.service.settings.account) / accounts.ACCOUNT_FILE
               if viewing else self._env())
        extra = {'api_factory': self.meta_api} if self.meta_api else {}
        result = connect_instagram(
            self.service.settings, env, say=lambda _text: None, ask_secret=lambda _question: secret,
            ask=self._wizard([('username', handle), ('Quando scade', _text(expires, 'Scadenza', 20)), ('COLLEGA @', '')]),
            **extra)
        if viewing:
            self.service = accounts.service_for(self._main, accounts.settings_for(main, self.service.settings.account))
        else:
            self._reload_main(with_saved(main, env))
        record_connection(self.service.settings, result)
        return {'username': result['username'], 'publishing_check': result['publishing_check']}

    def do_add_account(self, username: str, token: str = '') -> dict:
        """One more account. The token already in use is tried first, so often none has to be pasted."""
        handle = _text(username, 'Username', 40)
        secret = _text(token, 'Token')
        main = self._main.settings
        if not main.meta_ready():
            raise ValueError('Collega prima il tuo primo account Instagram')

        def ask_secret(_question):
            if not secret:
                raise ValueError('Il token che usi già non vede questo account: incolla il suo token nel campo qui sotto, '
                                 'oppure assegna l\'account allo stesso utente di sistema su Meta e riprova.')
            return secret

        extra = {'api_factory': self.meta_api} if self.meta_api else {}
        name = accounts.add_account(main, say=lambda _text: None, ask_secret=ask_secret,
                                    ask=self._wizard([('COLLEGA @', ''), ('Username dell', handle), ('Quando scade', '')]),
                                    **extra)
        return {'account': name}

    # --- image hosting -----------------------------------------------------------------
    def do_connect_hosting(self, address: str, bucket: str, access_key: str, secret_key: str, public_url: str) -> dict:
        secret = _text(secret_key, 'Secret Access Key', 256)
        env = self._env()
        result = connect_r2(
            self._main.settings, env, say=lambda _text: None, ask_secret=lambda _question: secret,
            ask=self._wizard([('ID account', _text(address, 'Indirizzo S3', 300)), ('Nome del bucket', _text(bucket, 'Bucket', 70)),
                              ('Indirizzo pubblico', _text(public_url, 'Indirizzo pubblico', 300)),
                              ('Access Key ID', _text(access_key, 'Access Key ID', 140))]),
            **self.r2_wizard)
        self._reload_main(with_saved(self._main.settings, env))
        return {'bucket': result['bucket'], 'public_url': result['public_base_url']}

    # --- the periodic check on this computer -------------------------------------------
    def _system(self, command: list[str]):
        return self.system_run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                               timeout=120, creationflags=NO_WINDOW, cwd=str(paths.resources()))

    def _scheduler_installed(self) -> bool | None:
        try:
            if os.name == 'nt':
                return self._system(['schtasks.exe', '/Query', '/TN', TASK_NAME]).returncode == 0
            if sys.platform == 'darwin':
                return (Path.home() / 'Library' / 'LaunchAgents' / 'it.repertica.instagram.publisher.plist').is_file()
        except (OSError, subprocess.SubprocessError):
            return None
        return None

    def do_scheduler(self, install: bool = True) -> dict:
        """Install or remove the check that runs every five minutes."""
        scripts = paths.resources() / 'scripts'
        # The installed app has no Python around it: the periodic check runs the packed engine.
        packed = str(paths.background_engine()) if install and paths.frozen() else None
        if os.name == 'nt':
            command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                       '-File', str(scripts / 'install-windows-task.ps1'), '-NoStart' if install else '-Remove',
                       *(['-Engine', packed] if packed else [])]
        else:
            command = ['/bin/bash', str(scripts / 'install-mac-agent.sh'),
                       *(['--engine', packed] if packed else []), *([] if install else ['--remove'])]
        try:
            result = self._system(command)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f'Non sono riuscito a modificare il controllo automatico: {exc}') from None
        if result.returncode != 0:
            raise ValueError('Non sono riuscito a modificare il controllo automatico: '
                             + (result.stderr or result.stdout or '').strip()[-300:])
        return {'installed': install}

    # --- the cloud ---------------------------------------------------------------------
    def _tool_runner(self, job: Job):
        """Runs Cloudflare's tool without a window, keeping the last lines of what went wrong for the screen."""
        def run_tool(command, **options):
            options.setdefault('capture_output', True)
            options.setdefault('text', True)
            options.setdefault('encoding', 'utf-8')
            options['errors'] = 'replace'
            options['creationflags'] = NO_WINDOW
            if 'input' not in options:
                options['stdin'] = subprocess.DEVNULL
            result = self.system_run(command, timeout=900, **options)
            if result.returncode != 0 and 'input' not in options:
                for line in ((result.stdout or '') + '\n' + (result.stderr or '')).strip().splitlines()[-12:]:
                    job.say(line)
            return result
        return run_tool

    def do_cloud_start(self, on: bool) -> dict:
        """Switch the cloud on or off in the background; ``cloud_job`` says how it is going."""
        if (self.job and not self.job.done) or (getattr(self, 'inbox_job', None) and not self.inbox_job.done):
            raise ValueError('C\'è già un\'operazione in corso: aspetta che finisca')
        service = self.service
        job = Job('on' if on else 'off')
        self.job = job

        run_tool = self._tool_runner(job)

        def answer(question: str) -> str:
            for phrase in (cloud_setup.ON_PHRASE, cloud_setup.OFF_PHRASE):
                if phrase in question:
                    return phrase                    # the button the owner pressed is this confirmation
            return ''

        def work():
            try:
                if on:
                    extra = {'which': self.which} if self.which else {}
                    job.ok = cloud_setup.switch_on(service, say=job.say, ask=answer, run=run_tool, **extra)
                else:
                    job.ok = cloud_setup.switch_off(service, say=job.say, ask=answer)
            except (ValueError, cloud.CloudError) as exc:
                job.say(str(exc))
            except Exception as exc:                 # noqa: BLE001 - shown in the window, there is no terminal
                job.say(f'Qualcosa è andato storto: {type(exc).__name__}: {str(exc)[:300]}')
            finally:
                job.done = True

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.job_thread = thread
        return job.view()

    def do_cloud_job(self) -> dict | None:
        return self.job.view() if self.job else None

    # --- new versions of the app ---------------------------------------------------------
    def do_update_check(self, current: str) -> dict:
        extra = {'opener': self.update_opener} if self.update_opener else {}
        return updates.check(_text(current, 'Versione', 20), **extra)

    def do_update_install(self, current: str) -> dict:
        """The owner pressed the button: download the newer installer into Downloads and open it."""
        folder = self.downloads or Path.home() / 'Downloads'
        folder.mkdir(parents=True, exist_ok=True)
        extra = {'opener': self.update_opener} if self.update_opener else {}
        installer = updates.download(_text(current, 'Versione', 20), folder, **extra)
        self.open_installer(installer)
        return {'path': str(installer)}

    # --- a post of uncertain outcome ----------------------------------------------------
    def do_resolve(self, draft_id: str, published: bool) -> dict:
        """The owner looked at the profile after an uncertain publication and says what they found."""
        return self.service.resolve(draft_id, bool(published))
