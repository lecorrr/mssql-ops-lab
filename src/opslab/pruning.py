"""Deletes backups that nobody needs any more. It is done from here, because the servers' key can only add files.

A rule of the bucket itself, "delete after 14 days", would be simpler. It would also delete the last good backup two
weeks after the backups have stopped, without a word. Here age alone never deletes anything.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from opslab import backups, catalog, databases, lab, sql, store

KEEP = dt.timedelta(days=14)


@dataclass(frozen=True)
class Backup:
    key: str
    database: str
    server: str
    is_full: bool
    started: dt.datetime


@dataclass(frozen=True)
class Result:
    deleted: int
    bytes: int
    kept: int
    locked: int


def not_needed(found: Iterable[Backup], one_each: set[str], now: dt.datetime, keep: dt.timedelta) -> list[Backup]:
    """What can go so that every moment of the time to keep can still be restored.

    A moment needs the last full backup before it and every log since. So for each database the newest full backup from
    before that time stays, with everything after it. If there is none, nothing goes. Of the databases in one_each every
    server has its own, and one server's backup is of no use to another.
    """
    chains: dict[tuple[str, str], list[Backup]] = defaultdict(list)
    for backup in found:
        chains[backup.database, backup.server if backup.database in one_each else ""].append(backup)
    gone = []
    for chain in chains.values():
        before = [backup.started for backup in chain if backup.is_full and backup.started <= now - keep]
        if before:
            gone += [backup for backup in chain if backup.started < max(before)]
    return sorted(gone, key=lambda backup: backup.key)


def prune(keep: dt.timedelta = KEEP) -> Result:
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
        one_each = {
            row["name"] for row in session.rows("SELECT DatabaseName AS name FROM bak.Policy WHERE OneEach = 1")
        }
    files = {file.key: file for file in store.files()}
    found = [
        Backup(
            str(row["key"]),
            str(row["database"]),
            str(row["server"]),
            row["kind"] == "full",
            dt.datetime.fromisoformat(str(row["started"])),
        )
        for row in catalog.describe_all(files.values())
    ]
    now = dt.datetime.now(tz=dt.UTC).replace(tzinfo=None)
    old = [files[backup.key] for backup in not_needed(found, one_each, now, keep)]
    deleted = [file for file in old if store.try_to_delete("operator", file, for_good=True)]
    backups.refresh_catalog()
    return Result(len(deleted), sum(file.size for file in deleted), len(found) - len(deleted), len(old) - len(deleted))
