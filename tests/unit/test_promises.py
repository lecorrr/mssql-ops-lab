"""`opslab verify` may only say that all is well if it has asked, and got an answer."""

from collections.abc import Callable

import pytest

from opslab import clocks, group, monitoring, promises, vault
from opslab.errors import LabError

OTHERS = ("_listener", "_replicas", "_backups", "_chains", "_totals", "_website", "_warehouse")


@pytest.fixture
def broken(monkeypatch: pytest.MonkeyPatch) -> Callable[[], dict[str, str]]:
    """What verify complains about in a lab in which everything is well, unless a test changes something."""
    for name in OTHERS:
        monkeypatch.setattr(promises, name, lambda: "")
    monkeypatch.setattr(group, "secondaries_needed", lambda: 1)
    monkeypatch.setattr(vault, "expiring", list)
    monkeypatch.setattr(clocks, "wrong", dict)
    monkeypatch.setattr(monitoring, "mails", list)
    monkeypatch.setattr(monitoring, "targets_down", list)
    monkeypatch.setattr(monitoring, "alerts_with_runbooks", list)
    return lambda: {promise: wrong for promise, wrong in promises.check() if wrong}


def test_nothing_is_wrong_when_everything_is_well(broken: Callable[[], dict[str, str]]) -> None:
    assert not broken()


def test_a_primary_that_confirms_what_nobody_else_has_breaks_a_promise(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(group, "secondaries_needed", lambda: 0)
    assert broken() == {"a commit waits for a second server": "it does not"}


def test_every_certificate_that_runs_out_is_named(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vault, "expiring", lambda: ["sql1", "s3"])
    assert broken() == {"no server's certificate runs out soon": "sql1, s3"}


def test_a_clock_that_runs_wrong_is_named_with_the_way_out(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(clocks, "wrong", lambda: {"sql1": 1.64, "sql4": 0.5})
    assert list(broken().values()) == [
        "sql1 counts 1.6 seconds in one, sql4 counts 0.5 seconds in one, until: make start"
    ]


def test_an_alert_that_fires_for_two_servers_is_named_once(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts = [("SlowDisk", "slow", {"server": "sql1"}), ("SlowDisk", "slow", {"server": "sql2"})]
    monkeypatch.setattr(monitoring, "alerts_with_runbooks", lambda: alerts)
    assert broken() == {"no alert is firing": "SlowDisk"}


def test_no_alert_is_not_good_news_if_nobody_could_send_one(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitoring, "targets_down", lambda: ["mssql sql1", "monitoring alertmanager:9093"])
    assert list(broken().values()) == ["mssql sql1, monitoring alertmanager:9093"]


def test_a_part_that_does_not_answer_is_a_broken_promise(
    broken: Callable[[], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def silent() -> list[str]:
        raise LabError("mailpit does not answer\nand more")

    monkeypatch.setattr(monitoring, "mails", silent)
    assert list(broken().values()) == ["mailpit does not answer"]
