"""A database of many gigabytes, on an instance of its own.

The commands are the same as for a small one, but nobody can wait for them any more. This measures each task twice: the
usual way, and the way it is done when the usual way takes hours.
"""

import datetime as dt
import json
import math
import os
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from opslab import databases, install, lab, room, servers, sql, vault
from opslab.errors import LabError

DATABASE = "big"
FOLDER = databases.FOLDER / "big"
RESULT = lab.MEASUREMENTS / "big.json"
MONTHS = [f"{number:02d}" for number in range(1, 13)]
# The first two are thrown away on the way. The last one still changes, and the others never do again.
FINISHED = MONTHS[2:-1]
CURRENT = MONTHS[-1]
# What a row needs in both indexes together. Measured.
BYTES_PER_ROW = 285
# So many rows are sorted in memory, even in a small instance that fills several months at the same time.
ROWS_AT_ONCE = 500_000
WORK = "/sql/work"
ONE_FILE = f"DISK = N'{WORK}/{DATABASE}_one.bak'"
FOUR_FILES = ", ".join(f"DISK = N'{WORK}/{DATABASE}_{number}.bak'" for number in range(1, 5))
CHANGING = f"DISK = N'{WORK}/{DATABASE}_changing.bak'"
LOG = f"DISK = N'{WORK}/{DATABASE}_log.trn'"
FAST = "COMPRESSION, CHECKSUM, FORMAT, MAXTRANSFERSIZE = 4194304, BUFFERCOUNT = 64"
# As a date and not as text. While other months are missing, a statement that compares with a text fails (error 679):
# SQL Server finds out too late which partitions it does not need.
SINCE_CURRENT = f"MovedAt >= CONVERT(datetime2(0), '2026-{CURRENT}-01')"


@dataclass(frozen=True)
class Comparison:
    task: str
    usual: str
    usual_s: float
    better: str
    better_s: float
    note: str = ""


def memory_mb() -> int:
    """compose.yaml reads the same setting."""
    return int(lab.setting("BIG_MEMORY_MB", "6144"))


def run(gigabytes: float, tell: Callable[[str], object], *, keep: bool = False) -> list[Comparison]:
    if problem := room.shortage(room.available_memory(), memory_mb() * 1024**2):
        raise LabError(f"{problem} Or stop the lab for as long as this takes: make stop")
    # What a power cut has left of an earlier run takes the room that this one needs.
    servers.destroy([lab.BIG.name])
    # The data, two compressed backups, the log and tempdb.
    room.check_disk(gigabytes * 2 + 8, room.docker_folder())
    vault.create()
    found = []
    try:
        servers.start([lab.BIG.name])
        # A quarter of the memory is for the system and for what SQL Server does not count.
        install.run(limit=lab.BIG.name, engine_memory_mb=str(memory_mb() * 3 // 4))
        tell("a server of its own is ready")
        rows, size_gib = _load(gigabytes)
        tell(f"{rows:,} rows with {size_gib:.1f} GiB are in it")
        for comparison in _measure():
            found.append(comparison)
            tell(f"{comparison.task}: {comparison.usual_s:.1f} s, and {comparison.better_s:.1f} s")
        _save(size_gib, rows, found)
    finally:
        if not keep:
            servers.destroy([lab.BIG.name])
            tell("the server is gone with its disks")
    return found


def _load(gigabytes: float) -> tuple[int, float]:
    """Several months at the same time, each into a table of its own that is handed over at the end."""
    per_month = int(gigabytes * 1e9 / BYTES_PER_ROW / len(MONTHS))
    chunks = math.ceil(per_month / ROWS_AT_ONCE)
    at_once = per_month // chunks
    month_mb = int(gigabytes * 1000 / len(MONTHS)) + 64
    files = ", ".join(
        f"FILEGROUP M{month} (NAME = M{month}, FILENAME = N'/sql/data/{DATABASE}_{month}.ndf', SIZE = {month_mb}MB,"
        " FILEGROWTH = 256MB)"
        for month in MONTHS
    )
    with sql.connect(lab.BIG.name, timeout_s=3600) as session:
        # Somebody may have thrown away only the container, and not its disks.
        session.run(f"DROP DATABASE IF EXISTS {DATABASE}")
        session.run(
            f"CREATE DATABASE {DATABASE}"
            f" ON PRIMARY (NAME = {DATABASE}, FILENAME = N'/sql/data/{DATABASE}.mdf', SIZE = 64MB), {files}"
            f" LOG ON (NAME = {DATABASE}_log, FILENAME = N'/sql/log/{DATABASE}_log.ldf', SIZE = 2048MB,"
            " FILEGROWTH = 512MB)"
        )
        # Nothing has to survive a crash while the history is being made.
        session.run(f"ALTER DATABASE {DATABASE} SET RECOVERY SIMPLE")
    with sql.connect(lab.BIG.name, DATABASE) as session:
        session.script(FOLDER / "tables.sql")

    def fill(month: str) -> None:
        with sql.connect(lab.BIG.name, DATABASE, timeout_s=36_000) as session:
            session.script(FOLDER / "month.sql", {"MONTH": month, "CHUNKS": str(chunks), "AT_ONCE": str(at_once)})

    pool = ThreadPoolExecutor(max_workers=min(os.cpu_count() or 1, 8))
    try:
        list(pool.map(fill, MONTHS))
    finally:
        # After Ctrl+C nobody waits for months that are half full. The server goes away, and their connections with it.
        pool.shutdown(wait=False, cancel_futures=True)
    with sql.connect(lab.BIG.name, DATABASE) as session:
        size = session.value("SELECT SUM(used_page_count) / 131072.0 AS gib FROM sys.dm_db_partition_stats")
    return chunks * at_once * len(MONTHS), float(size)


def _seconds(*statements: str, database: str = DATABASE) -> float:
    """With nothing in memory, or the second of two would only be faster because it came second."""
    with sql.connect(lab.BIG.name, database, timeout_s=36_000) as session:
        session.run("CHECKPOINT")
        session.run("DBCC DROPCLEANBUFFERS WITH NO_INFOMSGS")
        began = time.monotonic()
        for statement in statements:
            session.run(statement)
        return time.monotonic() - began


def _partition(month: str) -> int:
    """The first partition is for everything before the first month."""
    return int(month) + 1


def _measure() -> Iterator[Comparison]:
    second = MONTHS[1]
    yield Comparison(
        "Throw away the oldest month",
        "DELETE, 200,000 rows at a time",
        _seconds(
            f"WHILE 1 = 1 BEGIN DELETE TOP (200000) FROM dbo.Movement WHERE MovedAt < '2026-{second}-01';"
            " IF @@ROWCOUNT = 0 BREAK; END"
        ),
        "TRUNCATE of its partition",
        _seconds(f"TRUNCATE TABLE dbo.Movement WITH (PARTITIONS ({_partition(second)}))"),
    )
    yield Comparison(
        "Rebuild an index while people work",
        "all of it",
        _seconds("ALTER INDEX IX_Movement_Item ON dbo.Movement REBUILD WITH (ONLINE = ON)"),
        "the month that still changes",
        _seconds(
            f"ALTER INDEX IX_Movement_Item ON dbo.Movement REBUILD PARTITION = {_partition(CURRENT)} WITH (ONLINE = ON)"
        ),
    )
    yield Comparison(
        "Statistics from every row",
        "all of them",
        _seconds("UPDATE STATISTICS dbo.Movement IX_Movement_Item WITH FULLSCAN, INCREMENTAL = ON"),
        "the month that still changes",
        _seconds(
            f"UPDATE STATISTICS dbo.Movement IX_Movement_Item WITH RESAMPLE ON PARTITIONS ({_partition(CURRENT)})"
        ),
    )
    check_s = _seconds(f"DBCC CHECKDB ({DATABASE}) WITH NO_INFOMSGS")
    yield Comparison(
        "Look for damage",
        "DBCC CHECKDB",
        check_s,
        "WITH PHYSICAL_ONLY",
        _seconds(f"DBCC CHECKDB ({DATABASE}) WITH NO_INFOMSGS, PHYSICAL_ONLY"),
    )

    # A month that is over never changes again, and SQL Server can rely on that from now on.
    _seconds(f"ALTER DATABASE {DATABASE} SET RECOVERY FULL", database="master")
    for month in FINISHED:
        _seconds(f"ALTER DATABASE {DATABASE} MODIFY FILEGROUP M{month} READ_ONLY", database="master")
    yield Comparison(
        "Look for damage every night",
        "DBCC CHECKDB",
        check_s,
        "DBCC CHECKFILEGROUP of the month that still changes",
        _check_the_current_month(),
    )
    whole_s = _seconds(f"BACKUP DATABASE {DATABASE} TO {FOUR_FILES} WITH {FAST}", database="master")
    yield Comparison(
        "Full backup",
        "into one file",
        _seconds(
            f"BACKUP DATABASE {DATABASE} TO {ONE_FILE} WITH COMPRESSION, CHECKSUM, FORMAT, COPY_ONLY", database="master"
        ),
        "into four at the same time",
        whole_s,
    )
    # It is as large as the other four together, and nothing needs it any more.
    _seconds(f"EXEC sys.xp_delete_files N'{WORK}/{DATABASE}_one.bak'", database="master")
    _seconds(f"UPDATE TOP (1) PERCENT dbo.Movement SET Amount += 1 WHERE {SINCE_CURRENT}")
    yield Comparison(
        "The backup of every night",
        "all of it",
        whole_s,
        "the month that still changes",
        _seconds(f"BACKUP DATABASE {DATABASE} READ_WRITE_FILEGROUPS TO {CHANGING} WITH {FAST}", database="master"),
    )
    yield _restore()


def _check_the_current_month() -> float:
    """A check looks at a snapshot, so that people can go on working. SQL Server makes one by itself, usually.

    With a read-only filegroup in the database this build crashes in the middle of that (error 1823 and a dump).
    A snapshot that somebody has made by hand is fine, and it can be checked like any other database.
    """
    snapshot = f"{DATABASE}_check"
    with sql.connect(lab.BIG.name, DATABASE) as session:
        names = [row["name"] for row in session.rows("SELECT name FROM sys.database_files WHERE type_desc = 'ROWS'")]
    files = ", ".join(f"(NAME = {name}, FILENAME = N'{WORK}/{name}.ss')" for name in names)
    try:
        return _seconds(
            f"CREATE DATABASE {snapshot} ON {files} AS SNAPSHOT OF {DATABASE}",
            f"USE {snapshot}",
            f"DBCC CHECKFILEGROUP (M{CURRENT}) WITH NO_INFOMSGS",
            database="master",
        )
    finally:
        with sql.connect(lab.BIG.name) as session:
            session.run(f"DROP DATABASE IF EXISTS {snapshot}")


def _rows() -> int:
    with sql.connect(lab.BIG.name, DATABASE, timeout_s=3600) as session:
        return int(session.value("SELECT COUNT_BIG(*) AS found FROM dbo.Movement"))


def _restore() -> Comparison:
    """The server has burned down. How long until people can work with the current month?"""
    before = _rows()
    _seconds(f"BACKUP LOG {DATABASE} TO {LOG} WITH COMPRESSION, CHECKSUM, FORMAT", database="master")
    _seconds(f"DROP DATABASE {DATABASE}", database="master")
    whole_s = _seconds(
        f"RESTORE DATABASE {DATABASE} FROM {FOUR_FILES} WITH NORECOVERY",
        f"RESTORE LOG {DATABASE} FROM {LOG} WITH RECOVERY",
        database="master",
    )
    _expect_rows(before)
    _seconds(f"DROP DATABASE {DATABASE}", database="master")
    current_s = _seconds(
        f"RESTORE DATABASE {DATABASE} READ_WRITE_FILEGROUPS FROM {CHANGING} WITH PARTIAL, NORECOVERY",
        f"RESTORE LOG {DATABASE} FROM {LOG} WITH RECOVERY",
        database="master",
    )
    # People work already, and the finished months come back one after the other.
    _seconds(f"UPDATE TOP (1000) dbo.Movement SET Amount += 1 WHERE {SINCE_CURRENT}")
    rest_s = sum(
        _seconds(
            f"RESTORE DATABASE {DATABASE} FILEGROUP = N'M{month}' FROM {FOUR_FILES} WITH RECOVERY", database="master"
        )
        for month in FINISHED
    )
    _expect_rows(before)
    return Comparison(
        "Restore, until people can work",
        "all of it",
        whole_s,
        "the month that still changes first",
        current_s,
        f"The other months followed within {rest_s:.0f} s, while the current one was in use.",
    )


def _expect_rows(before: int) -> None:
    found = _rows()
    if found != before:
        raise LabError(f"The restored database has {found:,} rows, and there were {before:,}")


def _save(size_gib: float, rows: int, found: list[Comparison]) -> None:
    content = {
        "day": dt.datetime.now(tz=dt.UTC).date().isoformat(),
        "computer": room.computer(),
        "memory of the instance, GiB": round(memory_mb() / 1024, 1),
        "database, GiB": round(size_gib, 1),
        "rows": rows,
        "compared": [
            {**asdict(each), "usual_s": round(each.usual_s, 1), "better_s": round(each.better_s, 1)} for each in found
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
