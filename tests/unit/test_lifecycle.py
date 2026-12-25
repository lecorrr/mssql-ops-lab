"""What happens when the lab is started again, stopped and removed."""

import shutil
from pathlib import Path

import pytest

from opslab import lab, lifecycle, room, shell, turn
from opslab.errors import LabError


def test_nobody_is_told_that_less_than_nothing_is_free_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lab was off already, and `make stop` said "-0.0 GiB of memory are free again"."""
    available = iter([10 * room.GIB, 9 * room.GIB])
    monkeypatch.setattr(room, "docker_folder", lambda: lab.ROOT)
    monkeypatch.setattr(room, "available_memory", lambda: next(available))
    monkeypatch.setattr(shell, "compose", lambda *_, **__: "")
    assert lifecycle.stop().memory == 0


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
