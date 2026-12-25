"""The only module that prints. The rest of the package returns values or raises LabError."""

import os
import re
import sys
import time
from collections.abc import Iterable, Sequence

from opslab.errors import LabError

LONGEST_RULE = 60  # under a message of a thousand characters, a thousand dashes would only hide it


def say(text: str = "") -> None:
    try:
        print(text, flush=True)
    except BrokenPipeError:
        # Nobody reads this any more, as after `opslab status | head`. The work goes on: half an update would be worse.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def step(text: str) -> None:
    say(f"{time.strftime('%H:%M:%S')}  {text}")


def warn(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def confirm(question: str, answer: str) -> None:
    """For what cannot be undone. Without a terminal there is nobody to ask, and nobody has agreed."""
    if not sys.stdin.isatty():
        raise LabError(f"Nobody is here to answer: {question}")
    if input(question).strip() != answer:
        raise LabError("Nothing was done.")


def _cell(value: object) -> str:
    """One line, whatever is in it. A statement of twenty lines would otherwise tear its row apart."""
    return "" if value is None else re.sub(r"\s*\n\s*", " ", str(value).strip("\r\n"))


def table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    lines = [list(header), *([_cell(value) for value in row] for row in rows)]
    widths = [max(len(line[i]) for line in lines) for i in range(len(header))]
    for number, line in enumerate(lines):
        say("  ".join(cell.ljust(width) for cell, width in zip(line, widths, strict=True)).rstrip())
        if number == 0:
            say("  ".join(("-" * min(width, LONGEST_RULE)).ljust(width) for width in widths).rstrip())
