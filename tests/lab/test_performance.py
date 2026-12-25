"""Makes the trouble that a DBA is called for, and looks whether the toolbox can say what happened."""

import datetime as dt
import threading
import time
import uuid
from collections.abc import Iterator

import pytest

from opslab import lab, sql


@pytest.fixture
def toolbox() -> Iterator[sql.Session]:
    """The dba database of whichever server is the primary now."""
    with sql.connect(lab.LISTENER.name, "dba") as session:
        yield session


@pytest.fixture
def parts(service_admin: sql.Session) -> list[int]:
    return [
        service_admin.value(
            "INSERT INTO repair.Part (Code, Name, Price, InStock) OUTPUT inserted.PartId"
            " VALUES (%s, N'Шестерня', 10, 5)",
            (f"P-{uuid.uuid4().hex[:12]}",),
        )
        for _ in range(2)
    ]


def incidents(toolbox: sql.Session, kind: str, since: dt.datetime, word: str) -> list[sql.Row]:
    """The event session writes its file every five seconds."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        found = toolbox.rows("EXEC perf.ShowIncidents %s, %s", (since.isoformat()[:19], kind))
        matching = [row for row in found if word in (row["Statement"] or "")]
        if matching:
            return matching
        time.sleep(1)
    return []


def test_a_deadlock_is_written_down_with_both_sides(toolbox: sql.Session, parts: list[int]) -> None:
    began = toolbox.value("SELECT SYSUTCDATETIME() AS now")
    both_have_one = threading.Barrier(2)
    errors: list[int] = []

    def take(first: int, second: int) -> None:
        with sql.connect(lab.LISTENER.name, "service", name=f"counter {first}") as session:
            session.run("BEGIN TRANSACTION; UPDATE repair.Part SET Price += 1 WHERE PartId = %s", (first,))
            both_have_one.wait(timeout=10)
            try:
                session.run("UPDATE repair.Part SET Price += 1 WHERE PartId = %s", (second,))
                session.run("COMMIT")
            except sql.SqlError as error:
                errors.append(error.number)

    threads = [threading.Thread(target=take, args=pair) for pair in (parts, parts[::-1])]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == [1205], "one of the two is given up, and only one"
    found = incidents(toolbox, "deadlock", began, "repair.Part")
    assert len(found) == 1
    assert {found[0]["Program"], found[0]["OtherProgram"]} == {f"counter {part}" for part in parts}


def test_a_forgotten_transaction_is_found_while_it_blocks_and_afterwards(
    toolbox: sql.Session, parts: list[int]
) -> None:
    began = toolbox.value("SELECT SYSUTCDATETIME() AS now")
    statement = f"UPDATE repair.Part SET Price = 11 WHERE PartId = {parts[0]}"

    def wait_for_it() -> None:
        with sql.connect(lab.LISTENER.name, "service", name="the one who waits") as session:
            session.run(statement)

    with sql.connect(lab.LISTENER.name, "service", name="the one who forgot") as forgetful:
        forgetful.run("BEGIN TRANSACTION")
        forgetful.run(statement)
        waiting = threading.Thread(target=wait_for_it)
        waiting.start()
        time.sleep(1)

        tree = toolbox.rows("SELECT * FROM perf.BlockingNow ORDER BY HeadId, Level")
        assert [(row["Level"], row["Program"], row["State"]) for row in tree] == [
            (0, "the one who forgot", "sleeping"),
            (1, "the one who waits", "suspended"),
        ]
        assert tree[0]["OpenTransactions"] == 1
        alert = toolbox.rows("SELECT Waiting, LongestS FROM mon.Blocking")[0]
        assert alert["Waiting"] == 1
        assert alert["LongestS"] >= 0.5
        # The threshold is five seconds, and SQL Server looks every five.
        blocked = incidents(toolbox, "blocked", began, statement)
        forgetful.run("ROLLBACK")
    waiting.join(timeout=30)

    assert blocked[0]["Program"] == "the one who waits"
    assert (blocked[0]["OtherProgram"], blocked[0]["OtherState"]) == ("the one who forgot", "sleeping")
    slow = incidents(toolbox, "slow", began, statement)
    assert slow[0]["WaitedMs"] > 5000


def test_sql_servers_own_sessions_are_not_in_the_list(toolbox: sql.Session) -> None:
    """In every failover and after every start some of them wait for each other, for up to 20 seconds."""
    found = toolbox.rows("EXEC perf.ShowIncidents '2000-01-01', 'blocked'")
    assert [row for row in found if not row["Program"] and not row["OtherProgram"]] == []


def test_waits_of_a_period_say_what_it_was_spent_on(toolbox: sql.Session, parts: list[int]) -> None:
    toolbox.run("EXEC perf.TakeSnapshot")
    began = toolbox.value("SELECT MAX(TakenAt) AS at FROM perf.Snapshot")
    with sql.connect(lab.LISTENER.name, "service") as holder:
        holder.run("BEGIN TRANSACTION; UPDATE repair.Part SET Price = 12 WHERE PartId = %s", (parts[0],))
        with sql.connect(lab.LISTENER.name, "service") as other, pytest.raises(sql.SqlError) as error:
            other.run("SET LOCK_TIMEOUT 1500; UPDATE repair.Part SET Price = 13 WHERE PartId = %s", (parts[0],))
        assert error.value.number == 1222
        holder.run("ROLLBACK")
    toolbox.run("EXEC perf.TakeSnapshot")

    waits = toolbox.rows(
        "SELECT * FROM perf.WaitsBetween(%s, SYSUTCDATETIME()) ORDER BY WaitMs DESC", (began.isoformat()[:19],)
    )
    locks = [row for row in waits if row["WaitedFor"] == "locks"]
    assert sum(row["WaitMs"] for row in locks) >= 1400


def test_the_query_store_says_which_queries_cost_most(toolbox: sql.Session, service_admin: sql.Session) -> None:
    # The store leaves out what is cheap and ran fewer than 30 times, and begins to count from there.
    number = uuid.uuid4().int % 10**9
    for _ in range(60):
        service_admin.rows(f"SELECT COUNT(*) AS n, {number} AS mark FROM repair.StatusChange WHERE OrderId > 5")
    service_admin.run("EXEC sys.sp_query_store_flush_db")
    top = toolbox.rows("EXEC perf.ShowTopQueries N'service', 'executions', 1, 100")
    found = [row for row in top if str(number) in row["Statement"]]
    assert len(found) == 1
    assert 0 < found[0]["Executions"] <= 60


@pytest.mark.parametrize("call", ["N'nosuch'", "N'service', 'beauty'"])
def test_a_wrong_question_is_refused(toolbox: sql.Session, call: str) -> None:
    with pytest.raises(sql.SqlError) as error:
        toolbox.run(f"EXEC perf.ShowTopQueries {call}")
    assert error.value.number in {55071, 55072}


def test_advice_about_indexes_can_be_asked_for(toolbox: sql.Session) -> None:
    unread = toolbox.rows("EXEC perf.ShowIndexAdvice N'service'")
    assert all(row["Advice"] == "never read" for row in unread)
