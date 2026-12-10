"""What the packed engine runs: the same command line as ``python -m repertica_instagram``."""
import os
import sys

# The program that opens no window has no standard streams at all: give it silent ones.
for name, mode in (('stdin', 'r'), ('stdout', 'w'), ('stderr', 'w')):
    if getattr(sys, name) is None:
        setattr(sys, name, open(os.devnull, mode, encoding='utf-8'))

from repertica_instagram.__main__ import main  # noqa: E402

raise SystemExit(main())
