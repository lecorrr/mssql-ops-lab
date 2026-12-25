"""Before the other servers lose what they have, somebody has to be sure that this one is really alone."""

from contextlib import nullcontext

import pytest

from opslab import databases, group, packages, rebuild, servers, shell, sql, store

NAMES = ("service", "trade")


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
