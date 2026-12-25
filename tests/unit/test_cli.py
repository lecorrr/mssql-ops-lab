"""What the program refuses, and what it asks about first."""

import subprocess
import sys
from pathlib import Path

import pytest

from opslab import cli, lifecycle, pruning, store, turn
from opslab.errors import LabError


@pytest.fixture(autouse=True)
def _a_turn_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """These tests run beside each other, and maybe beside a lab that is in use."""
    monkeypatch.setattr(turn, "NOTE", tmp_path / "lock")


def test_an_error_of_the_lab_is_one_line_and_an_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise LabError("no room")

    monkeypatch.setattr(lifecycle, "start", fail)
    assert cli.main(["start"]) == 1
    assert capsys.readouterr().err == "start: no room\n"


def test_two_commands_do_not_change_the_lab_at_the_same_time(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    done: list[str] = []
    monkeypatch.setattr(lifecycle, "start", lambda: done.append("start"))
    with turn.take("drill"):
        assert cli.main(["start"]) == 1
    assert done == []
    assert "another command is changing the lab: drill, since" in capsys.readouterr().err
    assert cli.main(["start"]) == 0
    assert done == ["start"]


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


@pytest.mark.parametrize("deleted", [0, 3])
def test_the_store_only_tidies_up_when_something_is_gone(deleted: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """It writes its large files anew for that, and with many old backups that takes minutes."""
    tidied: list[bool] = []
    monkeypatch.setattr(pruning, "prune", lambda: pruning.Result(deleted, deleted * 10**9, 7, 1))
    monkeypatch.setattr(store, "give_room_back", lambda: tidied.append(True))
    assert cli.main(["prune"]) == 0
    assert tidied == [True] * (deleted > 0)
