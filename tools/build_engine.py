"""Packs the engine into a single program for the installer: the people who use the app need no Python.

    pip install . pyinstaller
    python tools/build_engine.py

Writes ``app/src-tauri/resources/engine/``. Then build the installer with
``npm run tauri:build -- --config src-tauri/tauri.bundle.conf.json`` in ``app/``.
It builds for the computer it runs on.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'app' / 'src-tauri' / 'resources' / 'engine'
# Files the engine reads besides its own code: (path in the repository, folder inside the program).
DATA = (
    ('src/repertica_instagram/assets', 'repertica_instagram/assets'),
    ('cloud/src', 'cloud/src'),
    ('cloud/schema.sql', 'cloud'),
    ('cloud/wrangler.toml', 'cloud'),
    ('inbox/src', 'inbox/src'),
    ('inbox/schema.sql', 'inbox'),
    ('inbox/wrangler.toml', 'inbox'),
    ('scripts/install-windows-task.ps1', 'scripts'),
    ('scripts/install-mac-agent.sh', 'scripts'),
    ('examples/carousel.json', 'examples'),
)


def build(name: str, work: Path, windowed: bool = False) -> None:
    command = [sys.executable, '-m', 'PyInstaller', '--onefile', '--noconfirm', '--clean', '--name', name,
               '--distpath', str(OUTPUT), '--workpath', str(work / name), '--specpath', str(work),
               '--paths', str(ROOT / 'src'), '--collect-data', 'tzdata']
    for source, target in DATA:
        command += ['--add-data', f'{ROOT / source}{os.pathsep}{target}']
    if windowed:
        command.append('--noconsole')
    command.append(str(ROOT / 'tools' / 'engine_entry.py'))
    subprocess.run(command, check=True)


def main() -> None:
    shutil.rmtree(OUTPUT, ignore_errors=True)
    OUTPUT.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix='repertica-engine-') as work:
        build('repertica-engine', Path(work))
        if os.name == 'nt':
            build('repertica-engine-bg', Path(work), windowed=True)
    for program in sorted(OUTPUT.iterdir()):
        print(f'{program.name}: {program.stat().st_size / 1_000_000:.1f} MB')


if __name__ == '__main__':
    main()
