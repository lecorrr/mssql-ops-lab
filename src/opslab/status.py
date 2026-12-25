"""One look at everything, for whoever has just been called: who works, who leads, what is late, what is alerting."""

import textwrap
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from opslab import cluster, databases, group, lab, monitoring, sql
from opslab.errors import LabError

BACKUPS = """
SELECT DatabaseName AS name, BackupType AS kind, AgeS AS age_s, AllowedS AS allowed_s, Files AS files
FROM mon.NewestBackup
ORDER BY DatabaseName, BackupType
"""
COPIES = """
SELECT DatabaseName AS name, BehindS AS behind_s, IsHeld AS held FROM mon.DelayedCopy ORDER BY DatabaseName
"""
LATE_JOBS = (
    "SELECT JobName AS name, SinceSuccessS AS since_s FROM mon.Job WHERE SinceSuccessS > AllowedS ORDER BY JobName"
)


@dataclass(frozen=True)
class Table:
    title: str
    header: Sequence[str]
    rows: Sequence[Sequence[object]]


def read() -> Iterator[Table]:
    """Each part by itself. What does not answer says so, and the others are shown all the same."""
    yield _part("Servers", ("server", "SQL Server"), _servers)
    yield _part("Group", ("replica", "role", "database", "state", "not sent", "not applied"), _group)
    yield _part("Cluster", ("setting", "is"), _cluster)
    yield _part("Newest backup in the store", ("database", "kind", "age", "allowed", ""), _backups)
    yield _part("Delayed copy on sql4", ("database", "behind", ""), _copies)
    yield _part("Jobs that are late", ("server", "job", "last success"), _late_jobs)
    yield _part("Alerts", ("alert", "for", "runbook"), _alerts)


def _part(title: str, header: Sequence[str], rows: Callable[[], list[Sequence[object]]]) -> Table:
    try:
        return Table(title, header, rows())
    except LabError as error:
        return Table(f"{title}: no answer", ("reason",), [(_first_line(error),)])


def _first_line(error: LabError) -> str:
    return textwrap.shorten(str(error).splitlines()[0], 110)


def _servers() -> list[Sequence[object]]:
    def answer(server: str) -> str:
        try:
            with sql.connect(server, login_timeout_s=3, timeout_s=5) as session:
                build = session.value("SELECT CONVERT(varchar(40), SERVERPROPERTY('ProductVersion'))")
        except LabError as error:
            return f"does not answer: {_first_line(error)}"
        return f"answers, {build}"

    return list(databases.everywhere(answer, lab.SERVERS).items())


def _group() -> list[Sequence[object]]:
    return [
        (
            state.replica, state.role.lower(), state.database or "-",
            "suspended" if state.suspended else (state.state or "not connected").lower(),
            f"{state.send_kb} KB", f"{state.redo_kb} KB",
        )
        for state in group.states()
    ]  # fmt: skip


def _cluster() -> list[Sequence[object]]:
    """Only what somebody may have left behind. Everything else about the cluster is in `pcs status`."""
    left = cluster.left_behind()
    needed = group.secondaries_needed()
    return [
        ("maintenance mode", "ON: the cluster watches and does nothing" if left.maintenance else "off"),
        ("primary pinned by", ", ".join(left.constraints) or "nothing"),
        ("servers on standby", ", ".join(left.standby) or "none"),
        ("secondaries needed for a commit", needed if needed else "0: THE PRIMARY PROMISES WHAT NOBODY ELSE HAS"),
    ]


def _backups() -> list[Sequence[object]]:
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
        return [
            (
                row["name"],
                row["kind"],
                span(row["age_s"]) if row["files"] else "none",
                span(row["allowed_s"]),
                "" if row["age_s"] <= row["allowed_s"] else "TOO OLD" if row["files"] else "MISSING",
            )
            for row in session.rows(BACKUPS)
        ]


def _copies() -> list[Sequence[object]]:
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
        return [(row["name"], span(row["behind_s"]), "held" if row["held"] else "") for row in session.rows(COPIES)]


def _late_jobs() -> list[Sequence[object]]:
    def late(server: str) -> list[sql.Row]:
        with sql.connect(server, databases.TOOLBOX, login_timeout_s=3, timeout_s=10) as session:
            return session.rows(LATE_JOBS)

    return [
        (server, row["name"], f"{span(row['since_s'])} ago")
        for server, rows in databases.everywhere(late, lab.SERVERS).items()
        for row in rows
    ]


def _alerts() -> list[Sequence[object]]:
    return [
        (
            name,
            ", ".join(f"{label} {labels[label]}" for label in monitoring.ABOUT if label in labels),
            runbook,
        )
        for name, runbook, labels in monitoring.alerts_with_runbooks()
    ]


def span(seconds: float) -> str:
    """The two largest units are enough to judge by."""
    days, rest = divmod(int(seconds), 86_400)
    hours, rest = divmod(rest, 3600)
    minutes, left = divmod(rest, 60)
    units = [(days, "d"), (hours, "h"), (minutes, "min"), (left, "s")]
    first = next((number for number, (count, _) in enumerate(units) if count), len(units) - 1)
    return " ".join(f"{count} {name}" for count, name in units[first : first + 2] if count) or "0 s"
