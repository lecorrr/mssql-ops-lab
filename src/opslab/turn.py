"""Commands that change the lab take turns. Two at the same time undo each other's work, or worse."""

import fcntl
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

from opslab import lab
from opslab.errors import LabError

NOTE = lab.ROOT / ".opslab.lock"


@contextmanager
def take(command: str) -> Iterator[None]:
    """Refuses if somebody else has the turn. The kernel ends a turn with its program, so there is never an old one."""
    with NOTE.open("a+", encoding="utf-8") as note:
        note.seek(0)
        try:
            fcntl.flock(note, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LabError(f"Nothing was done, because another command is changing the lab: {note.read()}") from None
        note.truncate()
        note.write(f"{command}, since {time.strftime('%H:%M:%S')}, process {os.getpid()}")
        note.flush()
        yield
