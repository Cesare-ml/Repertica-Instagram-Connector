"""The small jobs of the release workflow (.github/workflows/release.yml).

    python tools/release_asset.py check v1.2.3          the tag matches the version of the app
    python tools/release_asset.py smoke                 the packed engine really starts and draws a carousel
    python tools/release_asset.py collect windows-x64   copy the built installer to dist/ with its release name
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / 'app' / 'src-tauri'


def version() -> str:
    return json.loads((TAURI / 'tauri.conf.json').read_text(encoding='utf-8'))['version']


def asset_name(app_version: str, label: str) -> str:
    """The app picks its update by the end of this name (updates.installer_suffix)."""
    return f'Repertica-Instagram_{app_version}_{label}' + ('-setup.exe' if label.startswith('windows') else '.dmg')


def check(tag: str) -> None:
    if tag != f'v{version()}':
        raise SystemExit(f'Il tag {tag} non corrisponde alla versione {version()} in tauri.conf.json')


def smoke() -> None:
    engine = TAURI / 'resources' / 'engine' / ('repertica-engine.exe' if os.name == 'nt' else 'repertica-engine')
    with tempfile.TemporaryDirectory() as scratch:
        env = {**os.environ, 'REPERTICA_DATA_DIR': str(Path(scratch) / 'data'), 'REPERTICA_HOME': scratch}
        subprocess.run([str(engine), 'demo'], env=env, check=True, timeout=180)
    print('Il motore impacchettato funziona')


def collect(label: str) -> Path:
    pattern = ('nsis', '*-setup.exe') if label.startswith('windows') else ('dmg', '*.dmg')
    found = sorted((TAURI / 'target' / 'release' / 'bundle' / pattern[0]).glob(pattern[1]))
    if len(found) != 1:
        raise SystemExit(f'Mi aspettavo un solo installer, ne ho trovati {len(found)}')
    target = ROOT / 'dist' / asset_name(version(), label)
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(found[0], target)
    print(target)
    return target


if __name__ == '__main__':
    command, *rest = sys.argv[1:]
    {'check': check, 'smoke': smoke, 'collect': collect}[command](*rest)
