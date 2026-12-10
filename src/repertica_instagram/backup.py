"""A daily copy of the archive: posts, pictures, videos, approvals and history. Never keys or tokens.

The copy keeps a mirror of the draft files (only what is new is copied, nothing is ever deleted from it) and the
last 14 versions of the database. By default it goes in a folder next to the data folder; a folder on another disk,
or one that a cloud drive keeps in step, protects against losing the computer too.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__

CONFIG_FILE = 'backup.json'
MARKER = 'copia.json'                       # what tells a backup folder from any other folder
KEEP_DATABASES = 14
EVERY = timedelta(hours=20)
EXTRA_FILES = ('brand.json', 'brand-logo.png')
RESTORED = 'Ripristinato da una copia di sicurezza: controlla il profilo, poi approvalo e rimettilo in coda.'


class BackupError(ValueError):
    """A sentence for the owner."""


def default_folder(data_dir: Path) -> Path:
    return Path(data_dir).parent / f'{Path(data_dir).name}-copie'


def read_config(data_dir: Path) -> dict:
    try:
        saved = json.loads((Path(data_dir) / CONFIG_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    return {'enabled': saved.get('enabled', True) is not False,
            'folder': str(saved.get('folder') or default_folder(data_dir)),
            'last': saved.get('last'), 'error': saved.get('error')}


def write_config(data_dir: Path, **changes) -> dict:
    config = {**read_config(data_dir), **changes}
    path = Path(data_dir) / CONFIG_FILE
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(config), encoding='utf-8')
    temporary.replace(path)
    return config


def check_folder(data_dir: Path, folder: Path) -> Path:
    folder, data = Path(folder).expanduser(), Path(data_dir).resolve()
    if not folder.is_absolute():
        raise BackupError('Scegli una cartella')
    resolved = folder.resolve()
    if resolved == data or data in resolved.parents or resolved in data.parents:
        raise BackupError('Scegli una cartella separata da quella dei dati: la copia non può stare dentro l\'originale')
    return folder


def _archives(data_dir: Path) -> list[Path]:
    """The main archive and the ones of the other accounts, as paths relative to the data folder."""
    found = [Path('.')]
    accounts = Path(data_dir) / 'accounts'
    if accounts.is_dir():
        found += [Path('accounts') / child.name for child in sorted(accounts.iterdir())
                  if (child / 'repertica.db').is_file()]
    return found


def _mirror(source: Path, target: Path) -> int:
    """Copy the files that are not there yet, or changed. Returns how many."""
    copied = 0
    if not source.is_dir():
        return 0
    for file in source.rglob('*'):
        if not file.is_file():
            continue
        destination = target / file.relative_to(source)
        stat = file.stat()
        if destination.is_file():
            there = destination.stat()
            if there.st_size == stat.st_size and there.st_mtime >= stat.st_mtime - 2:
                continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.name + '.tmp')
        shutil.copy2(file, temporary)
        temporary.replace(destination)
        copied += 1
    return copied


def _copy_database(source: Path, target: Path) -> None:
    """SQLite's own way to copy a database that may be in use."""
    target.parent.mkdir(parents=True, exist_ok=True)
    original = sqlite3.connect(str(source), timeout=20)
    try:
        copy = sqlite3.connect(str(target))
        try:
            original.backup(copy)
        finally:
            copy.close()
    finally:
        original.close()


def make_backup(data_dir: Path, now: datetime | None = None) -> dict:
    data_dir = Path(data_dir)
    now = now or datetime.now(timezone.utc)
    folder = check_folder(data_dir, Path(read_config(data_dir)['folder']))
    stamp = now.strftime('%Y%m%d-%H%M%S')
    files = 0
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for part in _archives(data_dir):
            source, target = data_dir / part, folder / part
            files += _mirror(source / 'drafts', target / 'drafts')       # the files first: a database never
            if (source / 'repertica.db').is_file():                      # points at a file that is not copied yet
                temporary = target / 'database' / f'repertica-{stamp}.tmp'
                _copy_database(source / 'repertica.db', temporary)
                temporary.replace(temporary.with_suffix('.db'))
                for old in sorted((target / 'database').glob('repertica-*.db'))[:-KEEP_DATABASES]:
                    old.unlink()
            for name in EXTRA_FILES:
                if (source / name).is_file():
                    shutil.copy2(source / name, target / name)
        (folder / MARKER).write_text(json.dumps({'origin': str(data_dir.resolve()), 'at': now.isoformat(),
                                                 'version': __version__}), encoding='utf-8')
    except (OSError, sqlite3.Error) as exc:
        message = f'La copia di sicurezza non è riuscita: {exc}'
        write_config(data_dir, error=message[:300])
        raise BackupError(message) from None
    write_config(data_dir, last=now.isoformat(), error=None)
    return {'folder': str(folder), 'new_files': files}


def run_if_due(data_dir: Path, now: datetime | None = None) -> dict | None:
    """The daily copy, called by the periodic check. A failure is written down for the app to show, never raised."""
    now = now or datetime.now(timezone.utc)
    config = read_config(data_dir)
    if not config['enabled']:
        return None
    if config['last']:
        try:
            if now - datetime.fromisoformat(config['last']) < EVERY:
                return None
        except ValueError:
            pass
    try:
        return make_backup(data_dir, now)
    except BackupError as exc:
        write_config(data_dir, error=str(exc)[:300])
        return None


def _relocate(value, draft_id: str, folder: Path):
    """Every file path inside a post's description, pointed at the post's folder on this computer. A path is
    recognised by its end (``drafts/<post>/<file>``), however the rest of it was written."""
    if isinstance(value, dict):
        return {key: _relocate(item, draft_id, folder) for key, item in value.items()}
    if isinstance(value, list):
        return [_relocate(item, draft_id, folder) for item in value]
    if isinstance(value, str):
        parts = re.split(r'[\\/]+', value)
        if len(parts) >= 3 and parts[-2] == draft_id and parts[-3] == 'drafts':
            return str(folder / parts[-1])
    return value


def _same_place(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def restore(data_dir: Path, folder: Path, now: datetime | None = None) -> dict:
    """Bring the archive back from a copy.

    Nothing goes out by itself afterwards: every queued post is taken out of the queue, because some may have been
    published after the copy was made. The database being replaced is kept aside.
    """
    data_dir, folder = Path(data_dir).resolve(), Path(folder)
    now = now or datetime.now(timezone.utc)
    try:
        json.loads((folder / MARKER).read_text(encoding='utf-8'))['origin']
    except (OSError, ValueError, KeyError, TypeError):
        raise BackupError('In questa cartella non c\'è una copia di sicurezza di questo programma') from None
    check_folder(data_dir, folder)
    parts = [Path('.')] + [Path('accounts') / child.name for child in sorted((folder / 'accounts').glob('*'))
                           if list((child / 'database').glob('repertica-*.db'))]
    snapshots = {}
    for part in parts:
        found = sorted((folder / part / 'database').glob('repertica-*.db'))
        if found:
            snapshots[part] = found[-1]
    if Path('.') not in snapshots:
        raise BackupError('La copia è incompleta: manca l\'archivio dei post')
    posts = waiting = 0
    try:
        for part, snapshot in snapshots.items():
            target = data_dir / part
            target.mkdir(parents=True, exist_ok=True)
            database = target / 'repertica.db'
            if database.is_file():
                _copy_database(database, target / f'prima-del-ripristino-{now.strftime("%Y%m%d-%H%M%S")}.db')
            _mirror(folder / part / 'drafts', target / 'drafts')
            for name in EXTRA_FILES:
                if (folder / part / name).is_file():
                    shutil.copy2(folder / part / name, target / name)
            _copy_database(snapshot, database)
            con = sqlite3.connect(str(database), timeout=20)
            try:
                with con:
                    for draft_id, manifest_path in con.execute('SELECT id,manifest_path FROM drafts').fetchall():
                        posts += 1
                        home = target.resolve() / 'drafts' / draft_id
                        new_path = home / 'manifest.json'
                        if _same_place(manifest_path, new_path):
                            continue                  # same folder as before: left untouched, approval included
                        con.execute('UPDATE drafts SET manifest_path=? WHERE id=?', (str(new_path), draft_id))
                        if new_path.is_file():
                            manifest = json.loads(new_path.read_text(encoding='utf-8'))
                            new_path.write_text(json.dumps(_relocate(manifest, draft_id, home), ensure_ascii=False,
                                                           indent=2), encoding='utf-8')
                    waiting += con.execute("UPDATE jobs SET status='cancelled', last_error=? WHERE status IN ('scheduled','running')",
                                           (RESTORED,)).rowcount
                    con.execute("UPDATE drafts SET publish_state='needs_review', last_error=? WHERE publish_state='publishing'",
                                (RESTORED,))
            finally:
                con.close()
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise BackupError(f'Il ripristino non è riuscito: {exc}') from None
    return {'posts': posts, 'taken_out_of_queue': waiting}
