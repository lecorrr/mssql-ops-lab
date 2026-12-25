"""What happens when the lab is started again, stopped and removed."""

import shutil
from pathlib import Path

import pytest

from opslab import clocks, cluster, group, lab, lifecycle, monitoring, room, servers, shell, sql, store, turn
from opslab.errors import LabError


def test_the_monitoring_is_there_when_a_copy_does_not_come(monkeypatch: pytest.MonkeyPatch) -> None:
    """It used to be started last, so it was off in the one case in which somebody would have looked at it."""
    started: list[str] = []
    monkeypatch.setattr(room, "check", lambda _: None)
    monkeypatch.setattr(servers, "exist", lambda: True)
    monkeypatch.setattr(store, "start", lambda: started.append("store"))
    monkeypatch.setattr(servers, "start", lambda _: started.append("servers"))
    monkeypatch.setattr(clocks, "put_right", lambda: None)
    monkeypatch.setattr(cluster, "wait_for_primary", lambda **_: "sql1")
    monkeypatch.setattr(monitoring, "start", lambda: started.append("monitoring"))

    def in_vain(*_: object, **__: object) -> None:
        raise LabError("Not synchronized after 600 s: trade on sql3")

    monkeypatch.setattr(group, "wait_until_synchronized", in_vain)
    with pytest.raises(LabError, match="trade on sql3"):
        lifecycle.start()
    assert started == ["store", "servers", "monitoring"]


def test_nobody_has_to_make_room_for_a_lab_that_is_not_there(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_: float) -> None:
        raise LabError("Close something that uses 0.5 GiB")

    monkeypatch.setattr(room, "check", refuse)
    monkeypatch.setattr(servers, "exist", lambda: False)
    with pytest.raises(LabError, match="There are no servers yet"):
        lifecycle.start()


def test_nobody_is_told_that_less_than_nothing_is_free_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lab was off already, and `make stop` said "-0.0 GiB of memory are free again"."""
    available = iter([10 * room.GIB, 9 * room.GIB])
    monkeypatch.setattr(room, "docker_folder", lambda: lab.ROOT)
    monkeypatch.setattr(room, "available_memory", lambda: next(available))
    monkeypatch.setattr(shell, "compose", lambda *_, **__: "")
    monkeypatch.setattr(group, "primary", lambda: "sql1")
    monkeypatch.setattr(cluster, "write_everything_down", lambda _: None)
    assert lifecycle.stop().memory == 0


def test_everything_is_written_down_before_a_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The old primary took back page by page what it had not written yet, and the next start took four minutes."""
    done: list[str] = []
    monkeypatch.setattr(group, "primary", lambda: "sql3")
    monkeypatch.setattr(cluster, "write_everything_down", lambda server: done.append(f"CHECKPOINT on {server}"))
    monkeypatch.setattr(shell, "compose", lambda *command, **_: done.append(command[0]))
    lifecycle.stop()
    assert done == ["CHECKPOINT on sql3", "stop"]


def test_a_lab_without_a_primary_can_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    def nobody() -> str:
        raise sql.SqlError(20009, "nobody answers")

    done: list[str] = []
    monkeypatch.setattr(group, "primary", nobody)
    monkeypatch.setattr(shell, "compose", lambda *command, **_: done.append(command[0]))
    lifecycle.stop()
    assert done == ["stop"]


def test_what_could_not_be_deleted_is_named(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """It said that nothing was left, whatever was left."""
    (tmp_path / "packages").mkdir()
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    monkeypatch.setattr(lifecycle, "LEFTOVERS", (tmp_path / "packages", tmp_path / "secrets"))
    monkeypatch.setattr(turn, "NOTE", tmp_path / "note")
    monkeypatch.setattr(room, "docker_folder", lambda: tmp_path)
    monkeypatch.setattr(shell, "compose", lambda *_, **__: "")
    monkeypatch.setattr(shutil, "rmtree", lambda *_, **__: None)
    with pytest.raises(LabError, match=r"^All else is gone, but not packages\."):
        lifecycle.remove()
