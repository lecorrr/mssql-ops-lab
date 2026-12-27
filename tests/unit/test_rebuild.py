"""Before the other servers lose what they have, somebody has to be sure that this one is really alone."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from opslab import (
    catalog,
    databases,
    group,
    install,
    lab,
    packages,
    rebuild,
    replication,
    servers,
    shell,
    sql,
    store,
    vault,
)
from opslab.errors import LabError

NAMES = ("service", "trade")
ALONE = {"service": 0, "trade": 0}  # as `recover alone` leaves it: open, and in no group


@pytest.fixture
def done(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the program has done to servers. The first order to one of them ends the test."""
    orders: list[str] = []

    def order(server: str, script: str) -> None:
        orders.append(f"{server}: {script}")
        raise InterruptedError

    def start(names: list[str], *, without_cluster: bool = False) -> None:
        orders.append(f"start {' '.join(names)}{' without their cluster' if without_cluster else ''}")

    monkeypatch.setattr(store, "start", lambda: None)
    monkeypatch.setattr(servers, "start", start)
    monkeypatch.setattr(shell, "on_server", order)
    monkeypatch.setattr(databases, "drop", lambda server, name: orders.append(f"{server}: drop {name}"))
    return orders


def _open_databases(monkeypatch: pytest.MonkeyPatch, servers_: dict[str, dict[str, int]]) -> None:
    """Which databases people can write to on each server, and whether they are in the group. The others are off."""

    def connect(server: str, **_: object) -> object:
        if server not in servers_:
            raise sql.SqlError(20009, "nobody answers")
        rows = [{"name": name, "in_the_group": value} for name, value in servers_[server].items()]
        return nullcontext(SimpleNamespace(rows={rebuild.OPEN_FOR_WORK: rows}.__getitem__))

    monkeypatch.setattr(sql, "connect", connect)


@pytest.mark.parametrize(
    ("servers_", "is_alone"),
    [
        ({"sql3": ALONE}, True),
        ({"sql3": ALONE, "sql1": {}, "sql2": {}}, True),  # the others are back, and have nothing that is open
        ({"sql3": {"service": 1, "trade": 0}, "sql1": {}, "sql2": {}}, True),  # the way back has stopped in the middle
        ({"sql3": {"service": 1, "trade": 1}, "sql1": {}, "sql2": {}}, False),  # the primary of a group that is well
        ({"sql3": {}, "sql1": {"service": 1, "trade": 1}, "sql2": {}}, False),  # a secondary, where nobody works
        ({"sql3": {"service": 0}}, False),
        # The group was dropped here, and the cluster has made another server the primary.
        ({"sql3": ALONE, "sql1": {"service": 1, "trade": 1}, "sql2": {}}, False),
        ({"sql3": ALONE, "sql1": {}, "sql2": {"trade": 0}}, False),
    ],
)
def test_only_a_server_that_works_alone_gets_new_companions(
    servers_: dict[str, dict[str, int]], is_alone: bool, monkeypatch: pytest.MonkeyPatch, done: list[str]
) -> None:
    _open_databases(monkeypatch, servers_)
    if is_alone:
        with pytest.raises(LabError, match=r"^sql1: "):
            rebuild.three_again("sql3", NAMES)
        assert len(done) > 1
    else:
        with pytest.raises(LabError, match="Nothing was done"):
            rebuild.three_again("sql3", NAMES)
        assert done == ["start sql3"]


def test_the_old_cluster_is_off_before_a_database_is_dropped(monkeypatch: pytest.MonkeyPatch, done: list[str]) -> None:
    """It would make a server the primary that has just lost its databases. And two that come back are a majority."""
    _open_databases(monkeypatch, {"sql3": ALONE, "sql1": {}, "sql2": {}})
    with pytest.raises(LabError):
        rebuild.three_again("sql3", NAMES)
    assert done[:2] == ["start sql3", "start sql1 sql2 without their cluster"]
    assert sorted(done[2:]) == [f"{name}: {rebuild.CLUSTER_OFF}" for name in ("sql1", "sql2", "sql3")]


OPEN, CLOSED = "ONLINE", "RESTORING"
DROP = f"DROP AVAILABILITY GROUP {lab.GROUP}"
OPEN_BOTH = [f"RESTORE DATABASE [{name}] WITH RECOVERY, KEEP_REPLICATION" for name in NAMES]


def _last_server(
    monkeypatch: pytest.MonkeyPatch, states: dict[str, str], ready: dict[str, int], *, begun: bool = False
) -> list[str]:
    """sql3, and nobody else answers. Returns what is done to it from here on."""
    orders: list[str] = []
    answers = {
        rebuild.STATES: [{"name": name, "state": state} for name, state in {"master": OPEN, **states}.items()],
        rebuild.READY: [{"name": name, "ready": value} for name, value in ready.items()],
    }

    def connect(server: str, **_: object) -> object:
        if server != "sql3":
            raise sql.SqlError(20009, "nobody answers")
        return nullcontext(SimpleNamespace(rows=answers.__getitem__, run=orders.append))

    monkeypatch.setattr(sql, "connect", connect)
    monkeypatch.setattr(servers, "works_alone", lambda: "sql3" if begun else None)
    monkeypatch.setattr(shell, "on_server", lambda server, script: orders.append(f"{server}: {script}"))
    return orders


def test_the_last_server_leaves_the_group_and_opens_what_it_has(monkeypatch: pytest.MonkeyPatch) -> None:
    orders = _last_server(monkeypatch, dict.fromkeys(NAMES, OPEN), dict.fromkeys(NAMES, 1))
    assert rebuild.go_on_alone("sql3") == ["service", "trade"]
    note, *statements, address = orders
    assert statements == [DROP, *OPEN_BOTH]
    assert note == f"sql3: touch {servers.ALONE} && {rebuild.CLUSTER_OFF}"
    assert address.startswith(f"sql3: ip address show to {lab.LISTENER.address} |")
    assert f"ip address add {lab.LISTENER.address}/24 dev eth0 " in address


@pytest.mark.parametrize(
    ("states", "goes_on_with"),
    [
        ({"service": CLOSED, "trade": CLOSED}, OPEN_BOTH),
        ({"service": OPEN, "trade": CLOSED}, OPEN_BOTH[1:]),
        ({"service": OPEN, "trade": OPEN}, []),  # only the address was missing
    ],
)
def test_what_was_interrupted_goes_on(
    monkeypatch: pytest.MonkeyPatch, states: dict[str, str], goes_on_with: list[str]
) -> None:
    """The group was gone and the databases closed, and the second attempt said that there was nothing to open."""
    orders = _last_server(monkeypatch, states, {}, begun=True)
    assert rebuild.go_on_alone("sql3") == ["service", "trade"]
    assert orders[1:-1] == goes_on_with


@pytest.mark.parametrize(
    ("states", "ready", "options", "reason"),
    [
        (dict.fromkeys(NAMES, OPEN), {"service": 1, "trade": 0}, {}, "confirmed work is missing in: trade"),
        # Somebody has dropped the group, and nobody has looked before whether this server had everything.
        (dict.fromkeys(NAMES, CLOSED), {}, {}, "nobody can say"),
        ({}, {}, {"accept_loss": True}, "has no database of the group"),
    ],
)
def test_a_server_that_may_lack_confirmed_work_does_not_go_on(
    monkeypatch: pytest.MonkeyPatch,
    states: dict[str, str],
    ready: dict[str, int],
    options: dict[str, bool],
    reason: str,
) -> None:
    orders = _last_server(monkeypatch, states, ready)
    with pytest.raises(LabError, match=reason):
        rebuild.go_on_alone("sql3", **options)
    assert orders == []


def test_whoever_may_decide_it_can_accept_the_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    orders = _last_server(monkeypatch, dict.fromkeys(NAMES, OPEN), {"service": 1, "trade": 0})
    rebuild.go_on_alone("sql3", accept_loss=True)
    assert orders[1:-1] == [DROP, *OPEN_BOTH]


def test_nobody_goes_on_alone_while_another_server_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    orders = _last_server(monkeypatch, dict.fromkeys(NAMES, OPEN), dict.fromkeys(NAMES, 1))
    with pytest.raises(LabError, match="sql3 still answers"):
        rebuild.go_on_alone("sql2")
    assert orders == []


def test_without_the_recovery_server_the_last_step_says_what_is_missing(
    monkeypatch: pytest.MonkeyPatch, done: list[str]
) -> None:
    """All four servers were lost. By then the shops can sell, and nobody should think that all of it has failed."""
    _open_databases(monkeypatch, {"sql1": {}})
    with pytest.raises(LabError, match=r"^People can work again\. .*opslab replace sql4"):
        rebuild.connect_the_others(done.append)
    assert done == []


def test_with_the_recovery_server_the_website_gets_its_copy_again(
    monkeypatch: pytest.MonkeyPatch, done: list[str]
) -> None:
    def far_enough() -> None:
        raise InterruptedError

    _open_databases(monkeypatch, {lab.RECOVERY.name: {}})
    monkeypatch.setattr(replication, "start_over", far_enough)
    with pytest.raises(InterruptedError):
        rebuild.connect_the_others(done.append)


def test_the_primary_is_not_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packages, "fetch_missing", lambda: None)
    monkeypatch.setattr(group, "primary", lambda: "sql1")
    with pytest.raises(LabError, match=r"^sql1 is the primary\."):
        rebuild.replace("sql1", lambda _: None)


def test_what_the_old_server_was_getting_is_forgotten_before_a_new_one_comes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The primary was still waiting for the end of a copy, and so the new server got nothing at all."""
    steps: list[str] = []

    def installed(*, limit: str) -> None:
        steps.append(f"install the {limit}")
        raise InterruptedError  # far enough

    _open_databases(monkeypatch, {"sql1": {}})
    monkeypatch.setattr(packages, "fetch_missing", lambda: steps.append("fetch the packages"))
    monkeypatch.setattr(group, "primary", lambda: "sql1")
    monkeypatch.setattr(servers, "destroy", lambda names: steps.append(f"destroy {' '.join(names)}"))
    monkeypatch.setattr(group, "forget_copies", lambda server: steps.append(f"forget the copies for {server}"))
    monkeypatch.setattr(servers, "start", lambda names: steps.append(f"start {' '.join(names)}"))
    monkeypatch.setattr(install, "run", installed)
    with pytest.raises(InterruptedError):
        rebuild.replace("sql2", lambda _: None)
    assert steps == [
        "fetch the packages",
        "destroy sql2",
        "forget the copies for sql2",
        "start sql2",
        "install the replicas",
    ]


def _store(monkeypatch: pytest.MonkeyPatch, saved: dict[str, str]) -> None:
    """A store that has these backups, by database and kind."""
    monkeypatch.setattr(vault, "load", dict)
    monkeypatch.setattr(store, "start", lambda: None)
    monkeypatch.setattr(catalog, "read", lambda: [{"database": name, "kind": kind} for name, kind in saved.items()])


@pytest.mark.parametrize(
    ("saved", "missing"),
    [({}, "service or trade"), ({"service": "full"}, "trade"), ({"service": "full", "trade": "log"}, "trade")],
)
def test_the_old_servers_are_not_thrown_away_for_an_empty_store(
    monkeypatch: pytest.MonkeyPatch, done: list[str], saved: dict[str, str], missing: str
) -> None:
    """It used to find that out after it had destroyed them."""
    _store(monkeypatch, saved)
    monkeypatch.setattr(servers, "destroy", lambda _: done.append("destroy"))
    with pytest.raises(LabError, match=f"^Nothing was done: the store has no full backup of {missing}$"):
        rebuild.from_the_store(lambda _: None)
    assert done == []


def test_without_the_passwords_the_old_servers_stay_too(monkeypatch: pytest.MonkeyPatch, done: list[str]) -> None:
    def fail() -> None:
        raise LabError("lab.yml is missing")

    monkeypatch.setattr(vault, "load", fail)
    monkeypatch.setattr(store, "start", lambda: done.append("start the store"))
    monkeypatch.setattr(servers, "destroy", lambda _: done.append("destroy"))
    with pytest.raises(LabError, match="is missing"):
        rebuild.from_the_store(lambda _: None)
    assert done == []


@pytest.mark.parametrize("is_known", [True, False])
def test_after_the_worst_day_the_servers_are_not_older_than_the_backups(
    monkeypatch: pytest.MonkeyPatch, is_known: bool
) -> None:
    """With all four gone nobody could say which build had been running, and they came back with the oldest one."""
    oldest, newest = install.BUILDS[0], install.BUILDS[-1]
    _store(monkeypatch, dict.fromkeys(lab.GROUP_DATABASES, "full"))

    def build_of(server: str) -> str:
        if server == lab.RECOVERY.name and is_known:
            return oldest
        raise sql.SqlError(20009, "nobody answers")

    steps: list[str] = []

    def installed(*, limit: str, engine_build: str) -> None:
        steps.append(f"install {engine_build} on the {limit}")
        raise InterruptedError  # far enough

    monkeypatch.setattr(packages, "fetch_missing", lambda: steps.append("fetch the packages"))
    monkeypatch.setattr(install, "build_of", build_of)
    monkeypatch.setattr(servers, "destroy", lambda names: steps.append(f"destroy {' '.join(names)}"))
    monkeypatch.setattr(servers, "start", lambda names: steps.append(f"start {' '.join(names)}"))
    monkeypatch.setattr(install, "run", installed)
    with pytest.raises(InterruptedError):
        rebuild.from_the_store(lambda _: None)
    build = oldest if is_known else newest
    assert steps == [
        "fetch the packages",
        "destroy sql1 sql2 sql3",
        "start sql1 sql2 sql3",
        f"install {build} on the replicas",
    ]


@pytest.mark.parametrize(
    ("answers", "obeys", "expected"),
    [
        (True, True, ["suspend sql2", "destroy sql2"]),
        (True, False, ["destroy sql2"]),  # nobody trusts it any more, and this may be why
        (False, True, ["destroy sql2"]),  # it is lost already
    ],
)
def test_the_primary_is_told_before_a_server_goes_away_on_purpose(
    monkeypatch: pytest.MonkeyPatch, answers: bool, obeys: bool, expected: list[str]
) -> None:
    """Otherwise it waits ten seconds for an answer, and so does everybody who wants to pay."""
    steps: list[str] = []

    def connect(server: str, **_: object) -> object:
        if server != "sql2" or not answers:
            raise sql.SqlError(20009, "nobody answers")
        return nullcontext()

    def suspend(server: str) -> None:
        if not obeys:
            raise sql.SqlError(35215, "this is not allowed now")
        steps.append(f"suspend {server}")

    def destroy(names: list[str]) -> None:
        steps.append(f"destroy {' '.join(names)}")
        raise InterruptedError  # far enough

    monkeypatch.setattr(packages, "fetch_missing", lambda: None)
    monkeypatch.setattr(sql, "connect", connect)
    monkeypatch.setattr(group, "primary", lambda: "sql1")
    monkeypatch.setattr(group, "suspend", suspend)
    monkeypatch.setattr(servers, "destroy", destroy)
    with pytest.raises(InterruptedError):
        rebuild.replace("sql2", lambda _: None)
    assert steps == expected
