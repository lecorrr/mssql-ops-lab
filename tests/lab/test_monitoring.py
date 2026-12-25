"""What Prometheus will be told, read with the login that it uses."""

from collections.abc import Iterator

import pytest

from opslab import databases, lab, sql

VIEWS = {
    "Server", "Replica", "AvailabilityGroup", "Job", "Task", "NewestBackup", "DelayedCopy", "LastDrill",
    "DatabaseFile", "DatabaseLog", "Disk", "Blocking", "WaitTime", "Activity", "Certificate", "DamagedPage",
}  # fmt: skip


@pytest.fixture(params=lab.SERVERS, ids=lambda server: server.name)
def monitoring(request: pytest.FixtureRequest) -> Iterator[sql.Session]:
    with sql.connect(request.param.name, "dba", user="monitoring") as session:
        yield session


def test_monitoring_can_read_every_view(monitoring: sql.Session) -> None:
    names = {row["name"] for row in monitoring.rows("SELECT name FROM sys.views WHERE schema_id = SCHEMA_ID('mon')")}
    assert names == VIEWS
    for name in names:
        monitoring.rows(f"SELECT * FROM mon.{name}")


@pytest.mark.parametrize("statement", ["SELECT * FROM bak.StoredFile", "EXEC bak.RestoreDrill", "DELETE FROM ops.Run"])
def test_monitoring_can_do_nothing_else(statement: str) -> None:
    with sql.connect(lab.RECOVERY.name, "dba", user="monitoring") as session, pytest.raises(sql.SqlError) as error:
        session.run(statement)
    assert error.value.number == 229


def test_every_job_is_shown_with_a_limit(monitoring: sql.Session) -> None:
    jobs = monitoring.rows("SELECT * FROM mon.Job")
    planned = monitoring.value("SELECT COUNT(*) AS n FROM msdb.dbo.sysjobs WHERE name LIKE N'dba - %'")
    assert len(jobs) == planned
    assert all(job["AllowedS"] >= 300 for job in jobs)


def test_the_primary_sees_every_replica() -> None:
    with sql.connect(lab.LISTENER.name, "dba", user="monitoring") as session:
        rows = session.rows("SELECT * FROM mon.Replica WHERE DatabaseName = N'service'")
    assert {row["ReplicaName"] for row in rows} == {server.name for server in lab.REPLICAS}
    assert all(row["IsSynchronized"] for row in rows)
    assert sum(row["IsPrimary"] for row in rows) == 1


def test_a_difference_from_the_settings_shows() -> None:
    def count(server: str) -> int:
        with sql.connect(server, "dba", user="monitoring") as session:
            return int(session.value("SELECT Differences FROM mon.Server"))

    assert set(databases.everywhere(count, lab.SERVERS).values()) == {0}
    with sql.connect(lab.RECOVERY.name, "dba") as session:
        session.run("EXEC sys.sp_configure 'cost threshold for parallelism', 5; RECONFIGURE;")
        assert count(lab.RECOVERY.name) == 1
        drift = session.rows("SELECT * FROM cfg.Drift")[0]
        assert (drift["Setting"], drift["Expected"], drift["Found"]) == ("cost threshold for parallelism", "50", "5")
        session.run("EXEC cfg.Apply")
    assert count(lab.RECOVERY.name) == 0
