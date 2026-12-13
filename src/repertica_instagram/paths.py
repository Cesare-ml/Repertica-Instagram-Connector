"""Where the program's files are. It runs in two ways:

- from its source folder (developers, and anyone who cloned the repository): everything is relative to that folder;
- packed inside the app's installer (frozen with PyInstaller, see tools/build_engine.py): the program files are
  read-only, so the connections (``.env``) and the working copy of the cloud live in the user's own app folder.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = 'Repertica Instagram'
# Where Node.js usually is on a Mac: an app opened from the Finder does not see the terminal's PATH.
MAC_TOOL_DIRS = ('/usr/local/bin', '/opt/homebrew/bin')


def frozen() -> bool:
    return bool(getattr(sys, 'frozen', False))


def resources() -> Path:
    """The files that come with the program: cloud/, scripts/, examples/."""
    if frozen():
        return Path(getattr(sys, '_MEIPASS'))
    return Path(__file__).resolve().parents[2]


def home() -> Path:
    """The folder that holds this user's ``.env``."""
    chosen = os.getenv('REPERTICA_HOME', '').strip()
    if chosen:
        return Path(chosen).expanduser().resolve()
    if not frozen():
        return resources()
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / APP_NAME
    if os.name == 'nt':
        return Path(os.getenv('APPDATA') or Path.home() / 'AppData' / 'Roaming') / APP_NAME
    return Path.home() / '.config' / 'repertica-instagram'


def env_file() -> Path:
    return home() / '.env'


def cloud_dir() -> Path:
    """The folder the cloud is published from."""
    return (home() if frozen() else resources()) / 'cloud'


def prepare_cloud_dir(target: Path) -> None:
    """The installed program cannot write inside itself: publish the cloud from a fresh copy in the user's folder."""
    if frozen():
        shutil.copytree(resources() / 'cloud', target, dirs_exist_ok=True)


def inbox_dir() -> Path:
    """The folder the chat service is published from."""
    return (home() if frozen() else resources()) / 'inbox'


def prepare_inbox_dir(target: Path) -> None:
    if frozen():
        shutil.copytree(resources() / 'inbox', target, dirs_exist_ok=True)


def background_engine() -> Path:
    """The program the periodic check runs. On Windows the packed app has a second one that opens no window."""
    program = Path(sys.executable)
    if os.name == 'nt':
        quiet = program.with_name('repertica-engine-bg.exe')
        if quiet.is_file():
            return quiet
    return program


def find_tools_on_mac() -> None:
    if sys.platform == 'darwin':
        current = os.environ.get('PATH', '').split(os.pathsep)
        os.environ['PATH'] = os.pathsep.join([*current, *(d for d in MAC_TOOL_DIRS if d not in current)])
