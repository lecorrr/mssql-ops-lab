"""What the program refuses, and what it asks about first."""

import io
import subprocess
import sys
from pathlib import Path

import pytest

from opslab import cli, console, drills, history, lifecycle, pruning, rebuild, shell, store, turn
from opslab.errors import LabError


@pytest.fixture(autouse=True)
def _a_lab_of_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """These tests run beside each other, and maybe beside a lab that is in use."""
    monkeypatch.setattr(turn, "NOTE", tmp_path / "lock")
    _containers(monkeypatch, running=True)


def _containers(monkeypatch: pytest.MonkeyPatch, *, running: bool, there: bool = True) -> None:
    """What Docker says about the servers."""
    monkeypatch.setattr(
        shell, "compose", lambda *asked: "a container" if running or (there and "--all" in asked) else ""
    )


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


# Every command: does it change the lab, so that it has to wait for its turn? Does it need servers that run?
COMMANDS = [
    ("up", True, False), ("start", True, False), ("stop", True, False), ("purge", True, False),
    ("servers", True, False), ("recover alone sql3", True, False), ("recover three sql3", True, False),
    ("recover from-store", True, False),
    ("load", True, True), ("drill power-cut", True, True), ("case sniffing", True, True), ("move", True, True),
    ("patch", True, True), ("replicate", True, True), ("replace sql2", True, True),
    ("sell", False, True), ("status", False, True), ("verify", False, True), ("sql sql1", False, True),
    ("shell sql1", False, True), ("prune", False, True), ("explain", False, True),
    ("drill", False, False), ("case", False, False), ("big", False, False), ("sql big", False, False),
    ("shell big", False, False), ("packages", False, False), ("secrets", False, False), ("ssis", False, False),
    ("dashboards", False, False), ("numbers", False, False),
]  # fmt: skip


@pytest.mark.parametrize(
    ("typed", "changes", "asks"), COMMANDS, ids=lambda value: value if isinstance(value, str) else ""
)
def test_who_waits_for_a_turn_and_who_needs_the_servers(typed: str, changes: bool, asks: bool) -> None:
    parsed = cli.parser().parse_args(typed.split())
    assert (cli.changes_the_lab(parsed), cli.asks_the_servers(parsed)) == (changes, asks)


def test_no_command_is_missing_in_that_list() -> None:
    usage = cli.parser().format_usage()
    known = usage[usage.index("{") + 1 : usage.index("}")].replace("\n", "").replace(" ", "").split(",")
    assert {typed.split()[0] for typed, _, _ in COMMANDS} == set(known)


@pytest.mark.parametrize(
    ("typed", "there", "said"),
    [
        ("verify", False, "There are no servers yet. Build the lab with: make up"),
        ("verify", True, "The servers are switched off. Start them with: make start"),
        ("recover alone sql3", False, "There are no servers yet"),
        ("recover alone sql3", True, "The servers are switched off"),
        ("recover three sql3", False, "There are no servers yet"),
        ("recover three sql3", True, "Nobody is here to answer"),  # it starts them itself
    ],
)
def test_without_servers_a_command_says_what_to_do(
    typed: str, there: bool, said: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """On a computer without the lab `make verify` found nine promises broken, and ended with a traceback."""
    _containers(monkeypatch, running=False, there=there)
    command, *more = typed.split()
    assert cli.main([command, *more]) == 1
    assert capsys.readouterr().err.startswith(f"{command}: {said}")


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
