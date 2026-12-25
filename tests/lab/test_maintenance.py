"""The weekly work, on a small database of its own that is worn out on purpose."""

import threading
import time
import uuid
from collections.abc import Iterator

import pytest

from opslab import group, lab, sql


@pytest.fixture
def worn(toolbox: sql.Session) -> Iterator[sql.Session]:
    """A database that is looked after like the others, and is gone after the test."""
    name = f"worn_{uuid.uuid4().hex[:8]}"
    toolbox.run(f"CREATE DATABASE {name}; ALTER DATABASE {name} SET RECOVERY SIMPLE")
    try:
        toolbox.run(
            "INSERT INTO bak.Policy (DatabaseName, FullEveryH, OneEach, Reason) VALUES (%s, 24, 0, N'A test')", (name,)
        )
        with sql.connect(lab.RECOVERY.name, name) as session:
            session.run(
                "CREATE TABLE dbo.Thing"
                " (Id uniqueidentifier NOT NULL PRIMARY KEY, Number int NOT NULL, Text char(200) NOT NULL)"
            )
            # In order and full first, then with new rows in between, which splits the pages in halves.
            for rows in (40_000, 20_000):
                session.run(
                    "INSERT INTO dbo.Thing (Id, Number, Text)"
                    " SELECT TOP (%s) NEWID(), 1, 'x' FROM sys.all_columns AS A CROSS JOIN sys.all_columns AS B",
                    (rows,),
                )
            session.run("CREATE INDEX IX_Thing_Number ON dbo.Thing (Number)")
            yield session
    finally:
        toolbox.run(f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE {name}")
        toolbox.run(
            "DELETE FROM bak.Policy WHERE DatabaseName = %s; DELETE FROM ops.Run WHERE DatabaseName = %s", (name, name)
        )
        toolbox.run(
            "DELETE FROM msdb.dbo.suspect_pages WHERE database_id NOT IN (SELECT database_id FROM sys.databases)"
        )


def name_of(session: sql.Session) -> str:
    return str(session.value("SELECT DB_NAME() AS name"))


def last_run(toolbox: sql.Session, task: str, database: str) -> sql.Row:
    statement = "SELECT TOP (1) * FROM ops.Run WHERE Task = %s AND DatabaseName = %s ORDER BY RunId DESC"
    return toolbox.rows(statement, (task, database))[0]


def fullness(session: sql.Session) -> float:
    return float(
        session.value(
            "SELECT avg_page_space_used_in_percent AS pct"
            " FROM sys.dm_db_index_physical_stats(DB_ID(), OBJECT_ID('dbo.Thing'), 1, NULL, 'SAMPLED')"
            " WHERE index_level = 0"
        )
    )


def test_statistics_that_fell_behind_are_updated_and_others_are_not(toolbox: sql.Session, worn: sql.Session) -> None:
    changes = (
        "SELECT P.modification_counter AS n FROM sys.stats AS S"
        " CROSS APPLY sys.dm_db_stats_properties(S.object_id, S.stats_id) AS P WHERE S.name = 'IX_Thing_Number'"
    )
    worn.run("UPDATE dbo.Thing SET Number = 2 WHERE Id IN (SELECT TOP (9000) Id FROM dbo.Thing)")
    assert worn.value(changes) >= 9000
    toolbox.run("EXEC maint.UpdateStatistics %s", (name_of(worn),))
    assert worn.value(changes) == 0
    toolbox.run("EXEC maint.UpdateStatistics %s", (name_of(worn),))
    assert last_run(toolbox, "statistics", name_of(worn))["Detail"] == "0 statistics"


def test_an_index_with_half_empty_pages_is_rebuilt_once(toolbox: sql.Session, worn: sql.Session) -> None:
    assert fullness(worn) < 80
    rebuild = "EXEC maint.RebuildIndexes @DatabaseName = %s, @MinPages = 100, @MinFullPct = 80"
    toolbox.run(rebuild, (name_of(worn),))
    assert last_run(toolbox, "indexes", name_of(worn))["Detail"].startswith("1 of 1 indexes")
    assert fullness(worn) > 95
    toolbox.run(rebuild, (name_of(worn),))
    assert last_run(toolbox, "indexes", name_of(worn))["Detail"].startswith("0 of 0 indexes")


def test_a_rebuild_that_was_stopped_goes_on(toolbox: sql.Session, worn: sql.Session) -> None:
    database = name_of(worn)
    index = worn.value("SELECT name FROM sys.indexes WHERE object_id = OBJECT_ID('dbo.Thing') AND index_id = 1")

    def rebuild() -> None:
        with sql.connect(lab.RECOVERY.name, database) as session, pytest.raises(sql.SqlError):
            session.run(f"ALTER INDEX {index} ON dbo.Thing REBUILD WITH (ONLINE = ON, RESUMABLE = ON, MAXDOP = 1)")

    working = threading.Thread(target=rebuild)
    working.start()
    state = "SELECT state_desc AS state, percent_complete AS pct FROM sys.index_resumable_operations"
    deadline = time.monotonic() + 10
    while not worn.rows(state) and time.monotonic() < deadline:
        time.sleep(0.002)
    worn.run(f"ALTER INDEX {index} ON dbo.Thing PAUSE")
    working.join(timeout=30)
    assert worn.rows(state)[0]["state"] == "PAUSED"

    toolbox.run("EXEC maint.RebuildIndexes @DatabaseName = %s, @MinPages = 100000", (database,))
    assert worn.rows(state) == []
    assert last_run(toolbox, "indexes", database)["Detail"].startswith("1 of 1 indexes")


def test_damage_is_found_and_reported(toolbox: sql.Session, worn: sql.Session) -> None:
    database = name_of(worn)
    toolbox.run("EXEC maint.CheckDatabases %s", (database,))
    assert last_run(toolbox, "integrity", database)["Outcome"] == "succeeded"

    page = worn.value(
        "SELECT MAX(allocated_page_page_id) AS page FROM sys.dm_db_database_page_allocations"
        "(DB_ID(), OBJECT_ID('dbo.Thing'), 1, NULL, 'DETAILED') WHERE page_type = 1"
    )
    worn.run(f"ALTER DATABASE {database} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
    # Writes one wrong byte straight to the disk, the way a bad disk would, behind the back of the checksum.
    worn.run(f"DBCC WRITEPAGE ('{database}', 1, {page}, 4000, 1, 0x45, 1) WITH NO_INFOMSGS")
    worn.run(f"ALTER DATABASE {database} SET MULTI_USER")

    with pytest.raises(sql.SqlError, match="damaged-page") as error:
        toolbox.run("EXEC maint.CheckDatabases %s", (database,))
    assert error.value.number == 55061
    run = last_run(toolbox, "integrity", database)
    assert run["Outcome"] == "failed"
    assert "DBCC CHECKDB" in run["Detail"]
    assert toolbox.value("SELECT Pages FROM mon.DamagedPage") >= 1


def test_every_replica_can_check_its_own_disks() -> None:
    secondary = next(server.name for server in lab.REPLICAS if server.name != group.primary())
    with sql.connect(secondary, "dba") as session:
        session.run("EXEC maint.CheckDatabases N'service'")
        assert last_run(session, "integrity", "service")["Outcome"] == "succeeded"
