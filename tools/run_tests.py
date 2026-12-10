"""The test suite, as GitHub runs it.

Same as ``python -m unittest discover -s tests -v``; on GitHub each failure is also written as a note on the run,
so anyone can read what failed without opening the log.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def annotation(title: str, text: str) -> str:
    """GitHub's one-line form of an error note: line breaks and percent signs are written as codes."""
    body = text.strip()[-900:].replace('%', '%25').replace('\r', '').replace('\n', '%0A')
    return f'::error title={title}::{body}'


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if os.getenv('GITHUB_ACTIONS'):
        for test, trace in result.errors + result.failures:
            print(annotation(test.id(), trace), flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
