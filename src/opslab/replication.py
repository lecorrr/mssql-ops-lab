"""Sends the state of repair orders from the group to the website's database, and keeps doing so after a failover."""

import datetime as dt
import time

from opslab import databases, lab, sql, vault
from opslab.errors import LabError

SCRIPTS = databases.FOLDER / "replication"
SUBSCRIBER_DATABASE = "web"
LOG_IS_BEING_READ = 18752
RUNBOOK = "docs/runbooks/replication-behind.md"


def deploy() -> None:
    """Every step looks first whether it was done already.

    Half of a publication cannot be completed. SQL Server says that its agent exists already, and an agent that started
    before the publication was there reads nothing. So what has not come to its end is made anew.
    """
    if not _is_complete():
        _forget()
    distributor = lab.RECOVERY.name
    values = {
        "DISTRIBUTOR": distributor,
        "SUBSCRIBER": distributor,
        "LISTENER": lab.LISTENER.name,
        "DISTRIBUTOR_PASSWORD": vault.password("distributor_admin"),
        "REPLICATION_PASSWORD": vault.password("replication"),
        "MASTER_KEY": vault.password("master_key"),
    }
    databases.create(distributor, SUBSCRIBER_DATABASE)
    with sql.connect(distributor) as session:
        session.script(SCRIPTS / "distributor.sql", values)
        for replica in lab.REPLICAS:
            session.script(SCRIPTS / "publisher_at_distributor.sql", {**values, "REPLICA": replica.name})

    def introduce(server: str) -> None:
        with sql.connect(server) as session:
            session.script(SCRIPTS / "publisher.sql", values)

    databases.everywhere(introduce, lab.REPLICAS)
    if _is_published() and not _is_complete():
        # A server that introduces itself for the first time makes the distributor delete everything it has under that
        # name. If the publication was once made on a server of this name, it is gone there, without an error.
        _forget_at_the_publisher()
    with sql.connect(lab.LISTENER.name) as session:
        session.script(SCRIPTS / "publication.sql", values)
    with sql.connect(distributor) as session:
        session.script(SCRIPTS / "redirect.sql", values)


def _is_published() -> bool:
    with sql.connect(lab.LISTENER.name) as session:
        return bool(session.value("SELECT is_published FROM sys.databases WHERE name = N'service'"))


def _is_complete() -> bool:
    """A subscription becomes active when its first snapshot has been made, and that is the last of all steps."""
    active = "SELECT COUNT(*) FROM distribution.dbo.MSsubscriptions WHERE publisher_db = N'service' AND status = 2"
    with sql.connect(lab.RECOVERY.name) as session:
        is_distributor = session.value("SELECT OBJECT_ID(N'distribution.dbo.MSsubscriptions') AS id") is not None
        return is_distributor and bool(session.value(active))


def _forget() -> None:
    with sql.connect(lab.RECOVERY.name, timeout_s=300) as session:
        session.script(SCRIPTS / "forget.sql")
    _forget_at_the_publisher()


def _forget_at_the_publisher(timeout_s: float = 90) -> None:
    """The agent that reads the log keeps it to itself until it notices that nobody knows it any more."""
    began = time.monotonic()
    while True:
        try:
            with sql.connect(lab.LISTENER.name) as session:
                session.run("EXEC sys.sp_removedbreplication @dbname = N'service'")
            return
        except sql.SqlError as error:
            if error.number != LOG_IS_BEING_READ or time.monotonic() - began > timeout_s:
                raise
            time.sleep(1)


def start_over() -> None:
    """For databases that came out of a backup. The distributor remembers a log that is gone, and nothing fits."""
    _forget()
    deploy()


def differences() -> int:
    """How many rows the website's table does not have, has too many, or has in another state."""
    query = "SELECT OrderNumber, Status, CONVERT(varchar(23), ChangedAt, 126) AS at FROM {}"
    with sql.connect(lab.LISTENER.name, "service") as session:
        source = {tuple(row.values()) for row in session.rows(query.format("web.OrderStatus"))}
    with sql.connect(lab.RECOVERY.name, SUBSCRIBER_DATABASE) as session:
        if session.value("SELECT OBJECT_ID(N'dbo.OrderStatus') AS id") is None:
            return max(len(source), 1)
        copy = {tuple(row.values()) for row in session.rows(query.format("dbo.OrderStatus"))}
    return len(source ^ copy)


def wait_until_equal(timeout_s: float = 180) -> float:
    """Sends a heartbeat after everything else and waits for it at the other end. Returns the seconds that it took.

    Comparing the rows alone proves nothing. A copy that gets nothing any more is equal as long as nothing happens.
    """
    began = time.monotonic()
    with sql.connect(lab.LISTENER.name, "service") as session:
        sent_at = session.value("UPDATE web.Heartbeat SET BeatAt = SYSUTCDATETIME() OUTPUT inserted.BeatAt")
    while not _has_arrived(sent_at) or differences():
        if time.monotonic() - began > timeout_s:
            raise LabError(f"The website does not have everything after {timeout_s:.0f} s. See {RUNBOOK}")
        time.sleep(1)
    return time.monotonic() - began


def _has_arrived(sent_at: dt.datetime) -> bool:
    with sql.connect(lab.RECOVERY.name, SUBSCRIBER_DATABASE) as session:
        # While a new snapshot is put in place the table is not there.
        if session.value("SELECT OBJECT_ID(N'dbo.Heartbeat')") is None:
            return False
        arrived = "SELECT COUNT(*) FROM dbo.Heartbeat WHERE BeatAt >= CONVERT(datetime2(3), %s, 126)"
        return bool(session.value(arrived, (sent_at.isoformat(timespec="milliseconds"),)))
