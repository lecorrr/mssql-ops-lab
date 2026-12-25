"""Every moment of the last fourteen days has to stay restorable, whatever else goes."""

import datetime as dt

from opslab.pruning import Backup, not_needed

NOW = dt.datetime(2026, 12, 24, 12)  # noqa: DTZ001 - the names of the files are in UTC and do not say so
KEEP = dt.timedelta(days=14)


def backup(days_ago: float, kind: str = "full", database: str = "trade", server: str = "sql2") -> Backup:
    return Backup(
        f"{database}-{kind}-{days_ago:05.1f}-{server}",
        database,
        server,
        kind == "full",
        NOW - dt.timedelta(days=days_ago),
    )


def gone(*found: Backup, one_each: set[str] | None = None) -> list[str]:
    return [each.key for each in not_needed(found, one_each or set(), NOW, KEEP)]


def test_the_last_full_backup_before_the_time_stays_with_all_that_follows() -> None:
    chain = [
        backup(20),
        backup(19, "log"),
        backup(16),
        backup(15, "log"),
        backup(13, "log"),
        backup(9),
        backup(8, "log"),
    ]
    assert gone(*chain) == ["trade-full-020.0-sql2", "trade-log-019.0-sql2"]


def test_a_backup_exactly_as_old_as_the_time_to_keep_can_begin_the_chain() -> None:
    assert gone(backup(20), backup(14)) == ["trade-full-020.0-sql2"]


def test_when_backups_have_stopped_the_last_good_one_stays() -> None:
    """This is what a rule of the bucket would get wrong."""
    assert gone(backup(400), backup(399, "log"), backup(300, "log")) == []


def test_logs_without_a_full_backup_before_them_stay() -> None:
    """It looks useless, but a person should decide about something that should not be."""
    assert gone(backup(30, "log"), backup(9)) == []


def test_one_databases_backups_do_not_let_anothers_go() -> None:
    assert gone(backup(30), backup(15, database="service")) == []


def test_every_database_loses_what_it_does_not_need() -> None:
    found = [backup(days_ago, database=name) for name in ("trade", "service", "dwh") for days_ago in (30, 15)]
    assert gone(*found) == ["dwh-full-030.0-sql2", "service-full-030.0-sql2", "trade-full-030.0-sql2"]


def test_a_group_database_is_one_chain_whichever_server_made_the_backup() -> None:
    assert gone(backup(30, server="sql1"), backup(15, server="sql3")) == ["trade-full-030.0-sql1"]


def test_a_database_that_each_server_has_for_itself_is_one_chain_per_server() -> None:
    found = [backup(30, database="msdb", server="sql1"), backup(15, database="msdb", server="sql3")]
    assert gone(*found, one_each={"msdb"}) == []
