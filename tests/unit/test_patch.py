"""The order in which servers are updated, on a lab that is only pretended."""

from collections.abc import Sequence

import pytest

from opslab import backups, cluster, databases, group, install, lab, patch, shell
from opslab.errors import LabError

NEW, OLD = install.BUILDS[-1], install.BUILDS[0]


class Pretended:
    """Keeps what the real one would be like, and refuses what would hurt there."""

    def __init__(self, primary: str) -> None:
        self.primary = primary
        self.builds = dict.fromkeys((server.name for server in lab.SERVERS), OLD)
        self.suspended: set[str] = set()
        self.standby: set[str] = set()
        # The cluster takes a server back later than SQL Server does, and it does everything in its own order.
        self.coming_back: set[str] = set()
        # A changed setting that only counts after a restart.
        self.restart_due: set[str] = set()
        self.done: list[str] = []
        self.backed_up: list[str] = []
        self.broken = ""

    def install(self, playbook: str, limit: str, engine_build: str) -> None:
        assert playbook == "patch.yml"
        assert self.backed_up == [f"FULL {name}" for name in lab.GROUP_DATABASES], "no fresh backup"
        assert limit != self.primary, "people are working there"
        assert not self.coming_back, "if the primary failed now, the cluster would have nobody to put in its place"
        if limit != lab.RECOVERY.name:
            assert limit in self.suspended, "the primary would wait for it"
            assert limit in self.standby, "the cluster would take it for a failure"
        if limit == self.broken:
            raise LabError(f"{limit} has no space on its disk")
        self.builds[limit] = engine_build
        self.restart_due.discard(limit)
        self.done.append(limit)

    def on_server(self, server: str, script: str, timeout_s: float = 60) -> str:
        assert server in self.builds
        if script.startswith("pcs node standby"):
            self.standby.add(server)
        elif script.startswith("pcs node unstandby"):
            self.standby.remove(server)
            self.coming_back.add(server)
        else:
            assert script.startswith("test -e")
            return "yes\n" if server in self.restart_due else "\n"
        return ""

    def move(self, to: str) -> float:
        assert self.is_complete()
        assert not self.coming_back, "nobody could sell until the cluster has taken that server back"
        self.primary = to
        return 1.0

    def successor(self) -> str:
        return min(replica.name for replica in lab.REPLICAS if replica.name != self.primary)

    def resume(self, server: str) -> list[str]:
        resumed = list(lab.GROUP_DATABASES) if server in self.suspended else []
        self.suspended.discard(server)
        return resumed

    def is_complete(self) -> bool:
        return not self.suspended and not self.standby

    def wait(self, names: Sequence[str], timeout_s: float = 900) -> float:
        assert names == lab.GROUP_DATABASES
        assert timeout_s > 0
        assert self.is_complete(), "the next one would leave the primary alone"
        return 0.0

    def finish(self, server: str) -> None:
        assert server in self.builds
        self.coming_back.clear()


@pytest.fixture
def pretended(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Pretended:
    made = Pretended(request.param)
    monkeypatch.setattr(install, "run", made.install)
    monkeypatch.setattr(install, "build_of", made.builds.__getitem__)
    monkeypatch.setattr(shell, "on_server", made.on_server)
    monkeypatch.setattr(backups, "back_up", lambda kind, name: made.backed_up.append(f"{kind} {name}"))
    monkeypatch.setattr(cluster, "move_primary", made.move)
    monkeypatch.setattr(cluster, "successor", made.successor)
    monkeypatch.setattr(cluster, "wait_until_idle", made.finish)
    monkeypatch.setattr(group, "primary", lambda: made.primary)
    monkeypatch.setattr(group, "suspend", made.suspended.add)
    monkeypatch.setattr(group, "resume", made.resume)
    monkeypatch.setattr(group, "wait_until_synchronized", made.wait)
    monkeypatch.setattr(
        databases, "everywhere", lambda work, servers: {server.name: work(server.name) for server in servers}
    )
    return made


@pytest.mark.parametrize("pretended", ["sql1", "sql2", "sql3"], indirect=True)
def test_the_primary_is_the_last_and_moves_away_before_its_turn(pretended: Pretended) -> None:
    old = pretended.primary
    patch.roll(NEW, tell=str)
    assert set(pretended.builds.values()) == {NEW}
    assert pretended.done[0] == lab.RECOVERY.name
    assert pretended.done[-1] == old
    assert pretended.primary != old


@pytest.mark.parametrize("pretended", ["sql1"], indirect=True)
def test_a_server_that_is_done_is_left_alone(pretended: Pretended) -> None:
    pretended.builds.update(sql1=NEW, sql3=NEW, sql4=NEW)
    patch.roll(NEW, tell=str)
    assert pretended.done == ["sql2"]
    assert pretended.primary == "sql1", "nobody had to move"


@pytest.mark.parametrize("pretended", ["sql1"], indirect=True)
def test_a_server_whose_new_setting_waits_for_a_restart_gets_one(pretended: Pretended) -> None:
    pretended.restart_due.add("sql3")
    patch.roll(OLD, tell=str)
    assert pretended.done == ["sql3"]


@pytest.mark.parametrize("pretended", ["sql1"], indirect=True)
def test_without_anything_to_do_nothing_is_done(pretended: Pretended) -> None:
    told: list[str] = []
    patch.roll(OLD, tell=told.append)
    assert pretended.done == pretended.backed_up == []
    assert "already" in told[0]


@pytest.mark.parametrize("pretended", ["sql1"], indirect=True)
@pytest.mark.parametrize("broken", [server.name for server in lab.SERVERS])
def test_an_update_that_stopped_halfway_goes_on_when_it_is_started_again(pretended: Pretended, broken: str) -> None:
    """The databases of the server that it stopped at are still suspended then."""
    pretended.broken = broken
    with pytest.raises(LabError, match="no space"):
        patch.roll(NEW, tell=str)
    pretended.broken = ""
    pretended.backed_up.clear()
    patch.roll(NEW, tell=str)
    assert sorted(pretended.done) == [server.name for server in lab.SERVERS]
    assert pretended.is_complete()
