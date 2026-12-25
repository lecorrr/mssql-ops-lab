"""Makes the trouble that a DBA is called for, and looks whether the toolbox can say what happened."""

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
