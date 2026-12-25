"""The instance for the large database takes six gigabytes of memory, so it must not stay behind."""

import pytest

from opslab import big, install, lab, room, servers, vault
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
    assert steps == ["48 GiB of disk", "start big", *([] if keep else ["destroy big"])]
