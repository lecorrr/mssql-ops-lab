"""A server whose SQL Server counts its seconds wrong is found and starts once more."""

import datetime as dt
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from opslab import clocks, cluster, servers, shell, sql

BEGAN = dt.datetime(2026, 12, 25, 6, 31, 28)  # noqa: DTZ001 - SQL Server's SYSDATETIME() has no zone either


def _count(monkeypatch: pytest.MonkeyPatch, **ticks: int) -> dict[str, int]:
    """How many milliseconds each SQL Server counts while one second passes."""

    def connect(server: str) -> object:
        later = {"ticks": 5000 + ticks[server], "now": BEGAN + dt.timedelta(seconds=1)}
        answers = iter([{"ticks": 5000, "now": BEGAN}, later])
        return nullcontext(SimpleNamespace(rows=lambda _: [next(answers)]))

    monkeypatch.setattr(sql, "connect", connect)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    return ticks


def test_a_clock_may_be_a_little_wrong_but_not_more(monkeypatch: pytest.MonkeyPatch) -> None:
    _count(monkeypatch, sql1=1015, sql2=950, sql3=1641, sql4=500)
    assert clocks.wrong() == {"sql3": 1.641, "sql4": 0.5}


def test_they_start_one_after_the_other_until_all_are_right(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = _count(monkeypatch, sql1=1641, sql2=1000, sql3=1000, sql4=1641)
    after_the_start = iter([1000, 1230, 1000])
    done: list[str] = []

    def restart(_: str, server: str, **__: object) -> None:
        done.append(f"restart {server}")
        ticks[server] = next(after_the_start)

    monkeypatch.setattr(shell, "compose", restart)
    monkeypatch.setattr(servers, "wait_for_boot", lambda server: done.append(f"{server} is there"))
    monkeypatch.setattr(cluster, "wait_until_it_counts_on", lambda server: done.append(f"{server} could take over"))
    clocks.put_right()
    first = ["restart sql1", "sql1 is there", "sql1 could take over"]
    assert done == [*first, *["restart sql4", "sql4 is there"] * 2]


def test_a_clock_that_stays_wrong_does_not_keep_the_lab_from_starting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _count(monkeypatch, sql1=1641, sql2=1000, sql3=1000, sql4=1000)
    monkeypatch.setattr(shell, "compose", lambda *_, **__: None)
    monkeypatch.setattr(servers, "wait_for_boot", lambda _: None)
    monkeypatch.setattr(cluster, "wait_until_it_counts_on", lambda _: None)
    clocks.put_right()
    assert "make verify" in "".join(capsys.readouterr())
