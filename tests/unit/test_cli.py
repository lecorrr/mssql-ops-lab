"""What the program refuses, and what it asks about first."""

import io
import subprocess
import sys
from pathlib import Path

import pytest

from opslab import cli, console, drills, history, lifecycle, pruning, rebuild, store, turn
from opslab.errors import LabError


@pytest.fixture(autouse=True)
def _a_turn_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """These tests run beside each other, and maybe beside a lab that is in use."""
    monkeypatch.setattr(turn, "NOTE", tmp_path / "lock")


@pytest.mark.parametrize(
    "arguments",
    [
        [], ["drill", "earthquake"], ["sell", "--minutes", "0"], ["sell", "--per-second", "-5"],
        ["sell", "--minutes", "nan"], ["big", "--gb", "inf"], ["patch", "--to", "latest"], ["sql", "sql9"], ["replace"],
        ["recover"], ["load", "--scale", "huge"], ["drill", "power-cut", "--times", "0"],
        ["drill", "power-cut", "--times", "2.5"],
    ],
    ids=" ".join,
)  # fmt: skip
def test_what_makes_no_sense_is_refused(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as refused:
        cli.parser().parse_args(arguments)
    assert refused.value.code == 2
    assert "usage: opslab" in capsys.readouterr().err


def test_an_error_of_the_lab_is_one_line_and_an_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise LabError("no room")

    monkeypatch.setattr(lifecycle, "start", fail)
    assert cli.main(["start"]) == 1
    assert capsys.readouterr().err == "start: no room\n"


@pytest.mark.parametrize(
    "arguments",
    [
        ["purge"], ["load", "--replace"], ["replace", "sql2"], ["recover", "alone", "sql3"],
        ["recover", "alone", "sql3", "--accept-loss"], ["recover", "three", "sql3"], ["recover", "from-store"],
    ],
    ids=" ".join,
)  # fmt: skip
def test_nothing_is_deleted_when_nobody_is_there_to_agree(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Even if the right answer comes through a pipe."""
    deleted: list[object] = []
    for module, name in (
        (lifecycle, "remove"),
        (history, "load"),
        (rebuild, "replace"),
        (rebuild, "go_on_alone"),
        (rebuild, "three_again"),
        (rebuild, "from_the_store"),
    ):
        monkeypatch.setattr(module, name, lambda *found, **_: deleted.append(found))
    monkeypatch.setattr("sys.stdin", io.StringIO("yes\n"))  # no terminal
    assert cli.main(arguments) == 1
    assert "Nobody is here to answer" in capsys.readouterr().err
    assert deleted == []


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


@pytest.mark.parametrize(
    ("arguments", "changes"),
    [
        (["up"], True), (["start"], True), (["stop"], True), (["purge"], True), (["servers"], True), (["load"], True),
        (["drill"], False), (["drill", "power-cut"], True), (["case"], False), (["case", "sniffing"], True),
        (["move"], True), (["patch"], True), (["replicate"], True), (["replace", "sql2"], True),
        (["recover", "alone", "sql3"], True), (["recover", "three", "sql3"], True), (["recover", "from-store"], True),
        (["sell"], False), (["big"], False), (["status"], False), (["verify"], False), (["sql", "sql1"], False),
        (["shell", "sql1"], False), (["prune"], False), (["explain"], False), (["packages"], False),
        (["secrets"], False), (["ssis"], False), (["dashboards"], False), (["numbers"], False),
    ],
    ids=lambda value: " ".join(value) if isinstance(value, list) else "",
)  # fmt: skip
def test_who_has_to_wait_for_a_turn(arguments: list[str], changes: bool) -> None:
    assert cli.changes_the_lab(cli.parser().parse_args(arguments)) == changes


@pytest.mark.parametrize("answer", ["", "y", "YES", "no"])
def test_only_the_answer_that_was_asked_for_is_a_yes(answer: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: " yes ")
    console.confirm("Type yes to go on: ", "yes")
    monkeypatch.setattr("builtins.input", lambda _: answer)
    with pytest.raises(LabError, match="Nothing was done"):
        console.confirm("Type yes to go on: ", "yes")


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


def test_every_drill_says_what_it_breaks() -> None:
    assert [name for name in drills.DRILLS if drills.title(name) == name] == []
