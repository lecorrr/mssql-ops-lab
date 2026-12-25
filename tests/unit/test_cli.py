"""What the program refuses, and what it asks about first."""

import subprocess
import sys
from pathlib import Path

import pytest

from opslab import turn


@pytest.fixture(autouse=True)
def _a_turn_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """These tests run beside each other, and maybe beside a lab that is in use."""
    monkeypatch.setattr(turn, "NOTE", tmp_path / "lock")


def test_work_goes_on_when_nobody_reads_the_output_any_more(tmp_path: Path) -> None:
    """`opslab patch | head` must not stop in the middle of an update."""
    script = "from opslab import console; [console.say('x') for _ in range(5)]; open('done', 'w').close()"
    with subprocess.Popen(
        [sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp_path
    ) as program:
        assert program.stdout is not None
        assert program.stderr is not None
        program.stdout.close()
        assert (program.stderr.read(), program.wait(timeout=20)) == (b"", 0)
    assert (tmp_path / "done").exists()
