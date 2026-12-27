"""The instance for the large database takes six gigabytes of memory, so it must not stay behind."""

import contextlib
import threading
from types import SimpleNamespace

import pytest

from opslab import big, install, lab, room, servers, sql, vault
from opslab.errors import LabError


@pytest.mark.parametrize("keep", [False, True])
def test_a_server_that_could_not_be_installed_goes_away_too(monkeypatch: pytest.MonkeyPatch, keep: bool) -> None:
    steps: list[str] = []

    def installed(**_: object) -> None:
        raise LabError("no packages")

    monkeypatch.setattr(room, "available_memory", lambda: 64 * room.GIB)
    monkeypatch.setattr(room, "docker_folder", lambda: lab.ROOT)
    monkeypatch.setattr(room, "check_disk", lambda needed_gib, _: steps.append(f"{needed_gib:.0f} GiB of disk"))
    monkeypatch.setattr(vault, "create", lambda: None)
    monkeypatch.setattr(servers, "start", lambda names: steps.append(f"start {' '.join(names)}"))
    monkeypatch.setattr(servers, "destroy", lambda names: steps.append(f"destroy {' '.join(names)}"))
    monkeypatch.setattr(install, "run", installed)
    with pytest.raises(LabError, match="no packages"):
        big.run(20, lambda _: None, keep=keep)
    # The first time for what a power cut may have left. It can be as large as all that is needed now.
    assert steps == ["destroy big", "48 GiB of disk", "start big", *([] if keep else ["destroy big"])]


def test_nobody_waits_for_a_month_that_is_half_full(monkeypatch: pytest.MonkeyPatch) -> None:
    """With 120 GB a month takes a quarter of an hour, and Ctrl+C had to wait for all that were being filled."""
    gone = threading.Event()
    waited_for: list[str] = []

    def script(path: object, variables: dict[str, str] | None = None) -> None:
        if variables and variables["MONTH"] == big.MONTHS[0]:
            raise KeyboardInterrupt
        if variables:
            gone.wait(2)
            waited_for.append(variables["MONTH"])

    session = SimpleNamespace(run=lambda _: None, script=script)
    monkeypatch.setattr(sql, "connect", lambda *_, **__: contextlib.nullcontext(session))
    with pytest.raises(KeyboardInterrupt):
        big._load(1)
    assert waited_for == []
    gone.set()
