"""New versions of the app, from the releases of the project on GitHub.

The app looks at start and every few hours. When there is a newer release it says so; the installer for this computer
is downloaded and opened only when the person presses the button. The check is one anonymous read of a public page:
nothing about the person or their posts is sent. With no release to see (or a private repository) there is simply no
update.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import __version__

REPOSITORY = 'Cesare-ml/Repertica-Instagram-Connector'
MAX_SIZE = 600_000_000
VERSION = re.compile(r'v?(\d+)\.(\d+)\.(\d+)\Z')
PLAIN_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,150}\Z')


class UpdateError(ValueError):
    """A sentence for the owner."""


def repository() -> str:
    """A fork can point its builds at its own releases."""
    chosen = os.getenv('REPERTICA_UPDATE_REPOSITORY', '').strip()
    return chosen if re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', chosen) else REPOSITORY


def numbers(version: str) -> tuple[int, int, int] | None:
    found = VERSION.match(str(version or '').strip())
    return tuple(int(part) for part in found.groups()) if found else None


def installer_suffix(system: str = sys.platform, machine: str | None = None) -> str | None:
    """The end of the file name of the installer for this computer (see .github/workflows/release.yml)."""
    if system.startswith('win'):
        return '_windows-x64-setup.exe'
    if system == 'darwin':
        return '_macos-arm64.dmg' if (machine or platform.machine()).lower() in ('arm64', 'aarch64') else '_macos-x64.dmg'
    return None


def _request(url: str) -> Request:
    return Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': f'repertica-instagram/{__version__}'})


def latest_release(opener=urlopen) -> dict | None:
    try:
        with opener(_request(f'https://api.github.com/repos/{repository()}/releases/latest'), timeout=6) as response:
            release = json.loads(response.read(2_000_000).decode('utf-8'))
    except HTTPError as exc:
        if exc.code == 404:                  # no release yet, or the repository is private
            return None
        raise UpdateError(f'GitHub ha risposto con un errore ({exc.code}): riprova più tardi') from None
    except (URLError, OSError, ValueError):
        raise UpdateError('Non riesco a controllare gli aggiornamenti: controlla la connessione') from None
    return release if isinstance(release, dict) else None


def _installer(release: dict, suffix: str | None) -> dict | None:
    """The release file for this computer, only if it really is a file of this repository's releases."""
    start = f'https://github.com/{repository()}/releases/download/'
    for asset in release.get('assets') or []:
        name, url = str(asset.get('name') or ''), str(asset.get('browser_download_url') or '')
        if suffix and name.endswith(suffix) and PLAIN_NAME.match(name) and url.startswith(start):
            return asset
    return None


def _newer(release: dict | None, current: str) -> str | None:
    if not release or release.get('draft') or release.get('prerelease'):
        return None
    found, mine = numbers(release.get('tag_name')), numbers(current)
    return '.'.join(map(str, found)) if found and mine and found > mine else None


def check(current: str, opener=urlopen, suffix: str | None = None) -> dict:
    release = latest_release(opener)
    version = _newer(release, current)
    if not version:
        return {'available': False, 'version': None, 'notes': '', 'download': False}
    return {'available': True, 'version': version, 'notes': str(release.get('body') or '')[:2000],
            'download': _installer(release, suffix or installer_suffix()) is not None}


def download(current: str, folder: Path, opener=urlopen, suffix: str | None = None) -> Path:
    """Fetch the newer installer into ``folder``, complete and as GitHub describes it, or nothing at all."""
    release = latest_release(opener)
    if not _newer(release, current):
        raise UpdateError('Non c\'è nessun aggiornamento')
    asset = _installer(release, suffix or installer_suffix())
    if not asset:
        raise UpdateError('Questa versione non ha ancora un installer per il tuo computer: riprova più tardi')
    target = Path(folder) / asset['name']
    partial = target.with_name(target.name + '.part')
    digest, size = hashlib.sha256(), 0
    try:
        with opener(_request(asset['browser_download_url']), timeout=60) as response, partial.open('wb') as file:
            while block := response.read(1 << 20):
                size += len(block)
                if size > MAX_SIZE:
                    raise UpdateError('Il file è più grande del previsto: non lo apro')
                digest.update(block)
                file.write(block)
        expected = str(asset.get('digest') or '')
        if size != asset.get('size') or (expected.startswith('sha256:') and digest.hexdigest() != expected[7:].lower()):
            raise UpdateError('Il file scaricato non corrisponde a quello pubblicato: non lo apro. Riprova')
        partial.replace(target)
    except (URLError, OSError) as exc:
        raise UpdateError(f'Scaricamento non riuscito: {exc}') from None
    finally:
        partial.unlink(missing_ok=True)
    return target


def open_installer(path: Path) -> None:
    if os.name == 'nt':
        os.startfile(str(path))          # noqa: S606 - the installer the person has just asked for
    else:
        subprocess.Popen(['open', str(path)])
