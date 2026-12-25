"""The availability group as SQL Server sees it: who is the primary, and whether the others are up to date."""

import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from opslab import lab, sql
from opslab.errors import LabError

STATES = """
SELECT
    R.replica_server_name AS replica, S.role_desc AS role, S.connected_state_desc AS connected,
    N.database_name, D.synchronization_state_desc AS state, D.is_suspended AS suspended,
    D.log_send_queue_size AS send_kb, D.redo_queue_size AS redo_kb, D.secondary_lag_seconds AS lag_s
FROM sys.availability_replicas AS R
INNER JOIN sys.dm_hadr_availability_replica_states AS S ON S.replica_id = R.replica_id
LEFT JOIN sys.dm_hadr_database_replica_states AS D ON D.replica_id = R.replica_id
LEFT JOIN sys.availability_databases_cluster AS N ON N.group_database_id = D.group_database_id
ORDER BY R.replica_server_name, N.database_name
"""
ALL_REPLICAS = tuple(server.name for server in lab.REPLICAS)
RUNBOOK = "docs/runbooks/replica-not-synchronized.md"


@dataclass(frozen=True)
class State:
    replica: str
    role: str
    connected: bool
    database: str | None
    state: str | None
    suspended: bool
    send_kb: int
    redo_kb: int

    @property
    def is_good(self) -> bool:
        return self.connected and self.state == "SYNCHRONIZED" and not self.suspended


def states(server: str = lab.LISTENER.name) -> list[State]:
    """One line for each replica and database. Only the primary knows about all of them."""
    with sql.connect(server, timeout_s=20) as session:
        return [
            State(
                row["replica"], row["role"], row["connected"] == "CONNECTED", row["database_name"], row["state"],
                bool(row["suspended"]), row["send_kb"] or 0, row["redo_kb"] or 0,
            )
            for row in session.rows(STATES)
        ]  # fmt: skip


def primary() -> str:
    with sql.connect(lab.LISTENER.name) as session:
        return str(session.value("SELECT @@SERVERNAME"))


def secondaries_needed() -> int:
    """How many secondaries have to have a change before the primary confirms it. Without one there is no promise."""
    with sql.connect(lab.LISTENER.name) as session:
        return int(session.value("SELECT required_synchronized_secondaries_to_commit FROM sys.availability_groups"))


def has(database: str) -> bool:
    with sql.connect(lab.LISTENER.name) as session:
        query = "SELECT COUNT(*) FROM sys.availability_databases_cluster WHERE database_name = %s"
        return bool(session.value(query, (database,)))


def add(database: str) -> None:
    with sql.connect(lab.LISTENER.name, timeout_s=3600) as session:
        session.run(f"ALTER AVAILABILITY GROUP {lab.GROUP} ADD DATABASE [{database}]")


def remove(database: str) -> None:
    """The other replicas keep their copies, but nobody can open them any more. databases.drop gets rid of them."""
    with sql.connect(lab.LISTENER.name) as session:
        session.run(f"ALTER AVAILABILITY GROUP {lab.GROUP} REMOVE DATABASE [{database}]")


def suspend(server: str) -> None:
    """Tells the primary not to wait for this secondary any more, before the secondary goes away on purpose.

    Otherwise it finds out by itself when nothing has come for SESSION_TIMEOUT, and for these ten seconds nobody can
    commit anything.
    """
    with sql.connect(server) as session:
        for name in _local_databases(session, suspended=False):
            session.run(f"ALTER DATABASE [{name}] SET HADR SUSPEND")


def resume(server: str) -> list[str]:
    """A database that was suspended stays like that, also after a restart, until somebody says otherwise.

    Returns their names. Whether they really go on shows only when they are synchronized again.
    """
    with sql.connect(server) as session:
        names = _local_databases(session, suspended=True)
        for name in names:
            session.run(f"ALTER DATABASE [{name}] SET HADR RESUME")
    return names


def _local_databases(session: sql.Session, *, suspended: bool) -> list[str]:
    query = (
        "SELECT DB_NAME(database_id) AS name FROM sys.dm_hadr_database_replica_states"
        " WHERE is_local = 1 AND is_primary_replica = 0 AND is_suspended = %s ORDER BY 1"
    )
    return [row["name"] for row in session.rows(query, (int(suspended),))]


def wait_until_synchronized(
    databases: Sequence[str], timeout_s: float = 900, replicas: Collection[str] = ALL_REPLICAS
) -> float:
    """Waits until every replica has each database and commits together with the primary. Returns the seconds."""
    began = time.monotonic()
    wanted = {(replica, database) for replica in replicas for database in databases}
    missing = wanted
    while (waited_s := time.monotonic() - began) < timeout_s:
        missing = wanted - {(state.replica, state.database or "") for state in states() if state.is_good}
        if not missing:
            return waited_s
        time.sleep(0.5)
    names = ", ".join(f"{database} on {replica}" for replica, database in sorted(missing))
    raise LabError(f"Not synchronized after {timeout_s:.0f} s: {names}. See {RUNBOOK}")
