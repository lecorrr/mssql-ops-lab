"""Building the lab, as far as that can be tried without one."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from opslab import catalog, room, servers, sql, store, up
from opslab.errors import LabError


@pytest.mark.parametrize(("there_already", "asked_for"), [(False, up.DISK_GIB), (True, room.GOES_ON_GIB)])
def test_a_lab_that_is_there_does_not_ask_for_its_disk_again(
    monkeypatch: pytest.MonkeyPatch, there_already: bool, asked_for: int
) -> None:
    """`make up` can be repeated. After `make stop` it was refused, because the lab itself had filled the disk."""
    asked: list[float] = []
    monkeypatch.setattr(servers, "exist", lambda: there_already)
    monkeypatch.setattr(room, "check", asked.append)
    up.is_there_room()
    assert asked == [asked_for]


def _store_and_servers(monkeypatch: pytest.MonkeyPatch, saved: dict[str, str], there: dict[str, list[str]]) -> None:
    """Backups by database and kind, and the databases that each server has."""
    monkeypatch.setattr(
        catalog, "read", lambda: [{"database": database, "kind": kind} for database, kind in saved.items()]
    )

    def connect(server: str) -> object:
        rows = [{"name": name} for name in ["master", *there.get(server, [])]]
        return nullcontext(SimpleNamespace(rows=lambda _: rows))

    monkeypatch.setattr(sql, "connect", connect)


@pytest.mark.parametrize(
    ("saved", "there"),
    [
        ({}, {}),  # the first time
        ({"service": "full", "dba": "full"}, {"sql1": ["service"]}),  # it was interrupted after the first database
        ({"service": "full", "trade": "full"}, {"sql3": ["service", "trade"]}),  # one server still has them
        ({"trade": "log"}, {}),  # nobody can restore anything from that
    ],
)
def test_a_new_lab_and_one_that_is_there_are_built(
    monkeypatch: pytest.MonkeyPatch, saved: dict[str, str], there: dict[str, list[str]]
) -> None:
    _store_and_servers(monkeypatch, saved, there)
    up.expect_nothing_lost(up.databases_of_the_replicas())


@pytest.mark.parametrize(
    ("there", "lost"), [({}, "service or trade"), ({"sql2": ["service"]}, "trade"), ({"sql1": ["trade"]}, "service")]
)
def test_new_databases_do_not_take_the_place_of_lost_ones(
    monkeypatch: pytest.MonkeyPatch, there: dict[str, list[str]], lost: str
) -> None:
    """The runbook for the worst day said `opslab up`. The newest backups would have been those of an empty shop."""
    _store_and_servers(monkeypatch, {"service": "full", "trade": "full"}, there)
    with pytest.raises(LabError, match=f"No server has {lost}, .*recover from-store"):
        up.expect_nothing_lost(up.databases_of_the_replicas())


@pytest.mark.parametrize(
    ("bucket_is_new", "there_already", "saved", "starts"),
    [
        (True, False, {}, True),  # the first time
        (False, False, {}, True),  # it was interrupted before the first server
        (False, True, {"service": "full"}, True),
        (False, False, {"service": "full"}, False),
    ],
)
def test_that_the_servers_are_lost_is_noticed_before_new_ones_are_built(
    monkeypatch: pytest.MonkeyPatch, bucket_is_new: bool, there_already: bool, saved: dict[str, str], starts: bool
) -> None:
    started: list[str] = []
    monkeypatch.setattr(store, "start", lambda: None)
    monkeypatch.setattr(store, "prepare", lambda: bucket_is_new)
    monkeypatch.setattr(servers, "exist", lambda: there_already)
    monkeypatch.setattr(servers, "start", started.extend)
    _store_and_servers(monkeypatch, saved, {})
    with nullcontext() if starts else pytest.raises(LabError, match=r"No server has service, .*recover from-store"):
        up.start_servers()
    assert bool(started) == starts
