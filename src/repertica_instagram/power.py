"""Keep Windows awake while the unattended runner works.

A PC that falls asleep in the middle of a publication leaves an uncertain post that only a human can
resolve. Nobody touches the keyboard at 13:00, so Windows' idle timer can fire right during the upload.
"""
from __future__ import annotations

from contextlib import contextmanager
import os

ES_CONTINUOUS=0x80000000
ES_SYSTEM_REQUIRED=0x00000001


def _windows_set_state(flags:int) -> int:
    import ctypes
    from ctypes import wintypes
    function=ctypes.windll.kernel32.SetThreadExecutionState
    function.argtypes=[wintypes.DWORD]          # 0x80000000 does not fit the default signed int
    function.restype=wintypes.DWORD
    return int(function(flags))


@contextmanager
def keep_awake(set_state=None):
    """Ask Windows not to sleep for as long as the block runs. Best effort; does nothing elsewhere.

    Yields True when the request was accepted. The request belongs to the calling thread and is
    withdrawn when the block ends (and by Windows itself if the process dies).
    """
    if set_state is None and os.name=='nt':
        set_state=_windows_set_state
    if set_state is None:
        yield False
        return
    try:
        accepted=bool(set_state(ES_CONTINUOUS|ES_SYSTEM_REQUIRED))
    except Exception:
        accepted=False
    try:
        yield accepted
    finally:
        try:
            set_state(ES_CONTINUOUS)
        except Exception:
            pass
