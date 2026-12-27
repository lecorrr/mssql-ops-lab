"""Backups and restores, from the primary's data to a copy on another server, through the real store."""

import contextlib
import datetime as dt
import io
import re
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from minio.commonconfig import COMPLIANCE
from minio.error import S3Error
from minio.retention import Retention

from opslab import backups, group, lab, pruning, shell, sql, store

COPY = "service_manual_test"
DELAYED = "service_delayed"


def mark(service_admin: sql.Session) -> tuple[str, dt.datetime]:
    """Writes a row that can be recognised, and returns a moment right after it."""
    code = f"T-{uuid.uuid4().hex[:12]}"
    service_admin.run("INSERT INTO repair.Part (Code, Name, Price, InStock) VALUES (%s, N'Позначка', 1, 0)", (code,))
    # The log has its times from another clock than this one. Usually they are less than 10 ms apart.
    service_admin.run("WAITFOR DELAY '00:00:00.100'")
    moment = service_admin.value("SELECT SYSDATETIME() AS now")
    service_admin.run("WAITFOR DELAY '00:00:00.100'")
    return code, moment


def marks_in(toolbox: sql.Session, database: str, codes: list[str]) -> set[str]:
    wanted = ", ".join(["%s"] * len(codes))
    return {
        row["Code"]
        for row in toolbox.rows(f"SELECT Code FROM [{database}].repair.Part WHERE Code IN ({wanted})", codes)
    }


def log_backup() -> str:
    server = backups.back_up("LOG", "service")
    backups.refresh_catalog()
    return server


def restore(toolbox: sql.Session, moment: dt.datetime) -> None:
    toolbox.run("EXEC bak.RestoreCopy N'service', %s, %s", (COPY, moment.isoformat()[:23]))


@pytest.fixture(scope="module", autouse=True)
def _the_chain_is_whole() -> None:
    """These tests are about restores and need a chain that can be restored, whoever broke the last one."""
    backups.refresh_catalog()
    with sql.connect(lab.RECOVERY.name, "dba") as session:
        try:
            session.run("EXEC bak.CheckChains")
        except sql.SqlError as error:
            if error.number != 55055:
                raise
            for database in lab.GROUP_DATABASES:
                backups.start_new_chain(database)
            session.run("EXEC bak.CheckChains")


@pytest.fixture
def _no_copy_stays(toolbox: sql.Session) -> Iterator[None]:
    yield
    toolbox.run("IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = %s) EXEC bak.DropCopy %s", (COPY, COPY))


@pytest.mark.usefixtures("_no_copy_stays")
def test_a_copy_is_the_database_as_it_was_at_the_moment(service_admin: sql.Session, toolbox: sql.Session) -> None:
    before, moment = mark(service_admin)
    after, _ = mark(service_admin)
    # At once: a secondary makes this backup, and has not yet repeated what the primary has confirmed.
    server = log_backup()
    restore(toolbox, moment)

    assert marks_in(toolbox, COPY, [before, after]) == {before}
    assert server != group.primary(), "a secondary makes the backups while there is one"


@pytest.mark.usefixtures("_no_copy_stays")
def test_a_moment_after_which_nothing_happened_can_be_restored(
    service_admin: sql.Session, toolbox: sql.Session
) -> None:
    last, moment = mark(service_admin)
    log_backup()
    restore(toolbox, moment)
    assert marks_in(toolbox, COPY, [last]) == {last}


def test_a_moment_that_no_backup_has_yet_is_refused(service_admin: sql.Session, toolbox: sql.Session) -> None:
    log_backup()
    _, moment = mark(service_admin)
    with pytest.raises(sql.SqlError, match="and no further") as error:
        restore(toolbox, moment)
    assert error.value.number == 55047


def test_a_log_backup_taken_by_hand_breaks_the_chain_and_is_noticed(
    service_admin: sql.Session, toolbox: sql.Session
) -> None:
    log_backup()
    toolbox.run("EXEC bak.CheckChains")

    mark(service_admin)
    with sql.connect(group.primary()) as primary:
        primary.run("BACKUP LOG service TO DISK = N'/sql/work/by_hand.trn' WITH FORMAT")
    _, moment = mark(service_admin)
    log_backup()
    try:
        with pytest.raises(sql.SqlError, match="is missing") as error:
            toolbox.run("EXEC bak.CheckChains")
        assert error.value.number == 55055
        with pytest.raises(sql.SqlError) as error:
            restore(toolbox, moment)
        assert error.value.number == 55047
    finally:
        backups.start_new_chain("service")  # as the runbook says
    toolbox.run("EXEC bak.CheckChains")


def test_a_log_backup_with_nothing_new_in_it_is_no_missing_piece(toolbox: sql.Session) -> None:
    """A replica that is behind makes such ones. They are later than all others, and complete until an earlier time."""
    log_backup()
    toolbox.run("EXEC bak.CheckChains")
    toolbox.run(
        "INSERT INTO bak.StoredFile (Url, SizeBytes, DatabaseName, BackupType, ServerName, StartedAt, FinishedAt,"
        "  FirstLsn, LastLsn, FirstForkId, ForkId, DataBytes, CompleteUntil)"
        " SELECT TOP (1) CONCAT(Url, '.behind'), SizeBytes, DatabaseName, BackupType, ServerName,"
        "  DATEADD(SECOND, 1, StartedAt), FinishedAt, FirstLsn, LastLsn, FirstForkId, ForkId, DataBytes,"
        "  DATEADD(MINUTE, -1, CompleteUntil)"
        " FROM bak.StoredFile WHERE DatabaseName = N'service' AND BackupType = 'L' ORDER BY StartedAt DESC"
    )
    try:
        toolbox.run("EXEC bak.CheckChains")
    finally:
        toolbox.run("DELETE FROM bak.StoredFile WHERE Url LIKE '%.behind'")


@pytest.mark.parametrize("state", ["standby", "restoring"])
@pytest.mark.usefixtures("_no_copy_stays")
def test_a_copy_of_the_published_database_can_be_dropped(toolbox: sql.Session, state: str) -> None:
    """On standby the copy says that it is published too, and SQL Server does not drop what is published."""
    for kind in ("FULL", "LOG"):
        backups.back_up(kind, "service")
    backups.refresh_catalog()
    toolbox.run("EXEC bak.RestoreCopy N'service', %s, @Purpose = 'delayed'", (COPY,))
    if state == "restoring":
        toolbox.run("EXEC bak.ReadHeaders N'service'")
        url = toolbox.value("SELECT Url FROM bak.Chain(N'service', NULL) WHERE StepNo = 2")
        toolbox.run(f"RESTORE LOG [{COPY}] FROM URL = '{url}' WITH NORECOVERY")
    copy = "SELECT is_published, is_in_standby, state_desc AS state FROM sys.databases WHERE name = %s"
    found = toolbox.rows(copy, (COPY,))[0]
    assert found["is_published"]
    assert ("standby" if found["is_in_standby"] else found["state"].lower()) == state

    toolbox.run("EXEC bak.DropCopy %s", (COPY,))
    assert toolbox.rows(copy, (COPY,)) == []


@pytest.mark.parametrize("name", ["dba", "master"])
def test_a_restore_never_replaces_a_database_it_did_not_make(toolbox: sql.Session, name: str) -> None:
    with pytest.raises(sql.SqlError) as error:
        toolbox.run("EXEC bak.RestoreCopy @DatabaseName = N'service', @CopyName = %s", (name,))
    assert error.value.number == 55044
    with pytest.raises(sql.SqlError) as error:
        toolbox.run("EXEC bak.DropCopy %s", (name,))
    assert error.value.number == 55043


def test_an_empty_list_does_not_empty_the_catalog(toolbox: sql.Session) -> None:
    with pytest.raises(sql.SqlError) as error:
        toolbox.run("EXEC bak.SyncCatalog N'[]'")
    assert error.value.number == 55042


@pytest.fixture
def _a_moment_to_choose(service_admin: sql.Session, toolbox: sql.Session) -> None:
    """A drill needs a log that goes on after a full backup. How long after is only known to the second."""
    mark(service_admin)
    toolbox.run("WAITFOR DELAY '00:00:01.500'")
    log_backup()


@pytest.mark.usefixtures("_a_moment_to_choose")
def test_the_drill_restores_checks_and_drops_the_copy(toolbox: sql.Session) -> None:
    toolbox.run("EXEC bak.RestoreDrill N'service'")

    drill = toolbox.rows("SELECT TOP (1) * FROM bak.Drill WHERE DatabaseName = N'service' ORDER BY DrillId DESC")[0]
    assert drill["Error"] is None
    # None: the moment was before the first change after the full backup.
    assert drill["LastChangeAt"] is None or drill["LastChangeAt"] <= drill["AskedFor"]
    assert drill["RestoreMs"] > 0
    assert drill["CheckMs"] > 0
    assert toolbox.value("SELECT DB_ID(N'service_drill') AS id") is None


@pytest.fixture
def _new_delayed_copy(toolbox: sql.Session) -> None:
    """From the newest full backup. An older copy may stand before a hole that another test has made."""
    toolbox.run("IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = %s) EXEC bak.DropCopy %s", (DELAYED, DELAYED))
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")


@pytest.mark.usefixtures("_new_delayed_copy")
def test_the_delayed_copy_stops_right_before_the_mistake(service_admin: sql.Session, toolbox: sql.Session) -> None:
    kept, moment = mark(service_admin)
    price = service_admin.value("SELECT MAX(Price) AS price FROM repair.Part")
    service_admin.run("UPDATE repair.Part SET Price = 0")  # the WHERE is missing
    lost, _ = mark(service_admin)
    log_backup()
    toolbox.run("EXEC bak.HoldDelayedCopy N'service', %s", (moment.isoformat()[:23],))
    try:
        assert marks_in(toolbox, DELAYED, [kept, lost]) == {kept}
        assert toolbox.value(f"SELECT MAX(Price) AS price FROM {DELAYED}.repair.Part") == price
        # The job does not move it while somebody is looking.
        toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
        assert marks_in(toolbox, DELAYED, [kept, lost]) == {kept}
    finally:
        toolbox.run("EXEC bak.ReleaseDelayedCopy N'service'")
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
    assert marks_in(toolbox, DELAYED, [kept, lost]) == {kept, lost}


@pytest.mark.usefixtures("_new_delayed_copy")
def test_a_held_copy_goes_to_its_moment_and_nothing_moves_it_any_further(
    service_admin: sql.Session, toolbox: sql.Session
) -> None:
    """Not even a run that had begun before somebody asked for that."""
    kept, moment = mark(service_admin)
    lost, _ = mark(service_admin)
    try:
        with pytest.raises(sql.SqlError, match="Ask again in five minutes") as error:
            toolbox.run("EXEC bak.HoldDelayedCopy N'service', %s", (moment.isoformat()[:23],))
        assert error.value.number == 55049
        log_backup()
        # Nobody has to ask again: the next run brings it there.
        toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
        assert marks_in(toolbox, DELAYED, [kept, lost]) == {kept}
        toolbox.run("EXEC bak.RollCopyForward %s, '9999-12-31'", (DELAYED,))
        assert marks_in(toolbox, DELAYED, [kept, lost]) == {kept}
        # Somebody else wants to see an earlier moment. That cannot be, and it is no reason to let this one go.
        with pytest.raises(sql.SqlError, match="cannot go back") as error:
            toolbox.run("EXEC bak.HoldDelayedCopy N'service', %s", ((moment - dt.timedelta(hours=1)).isoformat()[:23],))
        assert error.value.number == 55050
        held = toolbox.value("SELECT HeldAt AS at FROM bak.Copy WHERE CopyName = %s", (DELAYED,))
        assert abs(held - moment) < dt.timedelta(milliseconds=2)
    finally:
        toolbox.run("EXEC bak.ReleaseDelayedCopy N'service'")


@pytest.mark.usefixtures("_new_delayed_copy")
def test_the_delayed_copy_gets_past_full_backups_on_a_server_that_has_read_nothing_yet(
    service_admin: sql.Session, toolbox: sql.Session
) -> None:
    """After a disaster there can be two new full backups before a copy on a new server has got that far."""
    first, _ = mark(service_admin)
    log_backup()
    backups.back_up("FULL", "service")
    backups.back_up("FULL", "service")
    second, moment = mark(service_admin)
    log_backup()
    toolbox.run(
        "UPDATE bak.StoredFile SET FinishedAt = NULL, FirstLsn = NULL, LastLsn = NULL, FirstForkId = NULL,"
        " ForkId = NULL, ForkPointLsn = NULL, DataBytes = NULL, CompleteUntil = NULL WHERE DatabaseName = N'service'"
    )
    toolbox.run("EXEC bak.HoldDelayedCopy N'service', %s", (moment.isoformat()[:23],))
    toolbox.run("EXEC bak.ReleaseDelayedCopy N'service'")
    assert marks_in(toolbox, DELAYED, [first, second]) == {first, second}


def files_of(toolbox: sql.Session, copy: str) -> list[str]:
    """What there is on the disk under the names that only this copy has."""
    return [
        row["path"]
        for folder in ("/sql/data", "/sql/log")
        for row in toolbox.rows(
            "SELECT full_filesystem_path AS path FROM sys.dm_os_enumerate_filesystem(%s, %s)", (folder, f"{copy}_*")
        )
    ]


def begins(toolbox: sql.Session, statement: str, copy: str) -> threading.Thread:
    """Somebody else runs it. Comes back while it is restoring the copy: the files are there, and the data is not."""
    who = f"restores {uuid.uuid4().hex[:8]}"
    # The files of an earlier copy would look like the beginning of this one.
    toolbox.run("IF DB_ID(%s) IS NOT NULL EXEC bak.DropCopy %s", (copy, copy))
    errors: list[sql.SqlError] = []

    def work() -> None:
        with sql.connect(lab.RECOVERY.name, "dba", name=who, timeout_s=300) as session:
            try:
                session.run(statement)
            except sql.SqlError as error:  # a test may cut it short
                errors.append(error)

    thread = threading.Thread(target=work, name=who)
    thread.start()
    until = time.monotonic() + 60
    while not files_of(toolbox, copy):
        assert thread.is_alive(), f"it ended before anybody saw it restore something: {errors}"
        assert time.monotonic() < until, "nobody began to restore it"
    return thread


@pytest.fixture
def half_made(toolbox: sql.Session) -> Iterator[threading.Thread]:
    """The delayed copy while its full backup is being restored. Yields the one who does that."""
    thread = begins(toolbox, "EXEC bak.RollDelayedCopies @DelayMin = 0", DELAYED)
    yield thread
    thread.join(timeout=60)
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")


def last_run(toolbox: sql.Session) -> sql.Row:
    return toolbox.rows(
        "SELECT TOP (1) RunId, Outcome, Detail FROM ops.Run WHERE Task = N'delayed copy' AND DatabaseName = N'service'"
        " ORDER BY RunId DESC"
    )[0]


def test_nobody_takes_a_copy_for_finished_that_is_still_being_restored(
    toolbox: sql.Session, half_made: threading.Thread
) -> None:
    """The job came by while a person was making one, and wrote down "succeeded, at 15:38". It was 18:40."""
    first = last_run(toolbox)
    assert first["Outcome"] == "running"
    began = toolbox.value("SELECT SYSDATETIME() AS now")
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
    # The first one may be busy with the next database by now. With this one it has to be through.
    assert toolbox.value("SELECT Outcome FROM ops.Run WHERE RunId = %s", (first["RunId"],)) == "succeeded"
    newest = toolbox.value(
        "SELECT MAX(CompleteUntil) AS at FROM bak.StoredFile WHERE DatabaseName = N'service' AND CompleteUntil < %s",
        (began.isoformat()[:23],),
    )
    assert reached(toolbox) >= newest


def cut_short(toolbox: sql.Session, somebody: threading.Thread) -> None:
    session = toolbox.value("SELECT session_id FROM sys.dm_exec_sessions WHERE program_name = %s", (somebody.name,))
    assert session, "it was over before anybody could cut it short"
    toolbox.run(f"KILL {session}")
    somebody.join(timeout=60)


def test_a_copy_whose_restore_was_cut_short_is_made_again(toolbox: sql.Session, half_made: threading.Thread) -> None:
    """After a power cut there was half a copy, for ever, and the job called that a success every five minutes."""
    cut_short(toolbox, half_made)
    with pytest.raises(sql.SqlError, match="was cut short") as error:
        toolbox.run("EXEC bak.RollCopyForward %s, '9999-12-31'", (DELAYED,))
    assert error.value.number == 55059
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
    assert last_run(toolbox)["Outcome"] == "succeeded"
    assert marks_in(toolbox, DELAYED, ["no such code"]) == set()  # it can be read


@pytest.mark.usefixtures("_a_moment_to_choose")
def test_a_drill_that_was_cut_short_proves_nothing(toolbox: sql.Session) -> None:
    """Its row was written at the beginning, without an error. So as far as anybody knew, the last drill had worked."""
    how_many = "SELECT COUNT(*) AS n FROM bak.Drill WHERE Error IS NULL"
    good = toolbox.value(how_many)
    cut_short(toolbox, begins(toolbox, "EXEC bak.RestoreDrill N'service'", "service_drill"))
    assert toolbox.value(how_many) == good

    toolbox.run("EXEC bak.RestoreDrill N'service'")  # and what it has left behind is in nobody's way
    assert toolbox.value(how_many) == good + 1
    assert files_of(toolbox, "service_drill") == []


def stray_files(toolbox: sql.Session) -> set[str]:
    return {row["Path"] for row in toolbox.rows("SELECT Path FROM ops.StrayFile")}


def test_dropping_half_a_copy_leaves_no_files(toolbox: sql.Session, half_made: threading.Thread) -> None:
    """SQL Server drops the database and leaves its files, as large as the real ones. Nobody would ever find them."""
    cut_short(toolbox, half_made)
    assert files_of(toolbox, DELAYED)
    toolbox.run("EXEC bak.DropCopy %s", (DELAYED,))
    assert files_of(toolbox, DELAYED) == []


@pytest.mark.usefixtures("_no_copy_stays")
def test_a_file_that_was_left_behind_is_in_nobodys_way(service_admin: sql.Session, toolbox: sql.Session) -> None:
    """Somebody has dropped half a copy by hand. After that no restore worked any more, and nothing said why."""
    code, moment = mark(service_admin)
    log_backup()
    left = f"/sql/data/{COPY}_1.mdf"
    shell.on_server(lab.RECOVERY.name, f"install --owner=mssql --group=mssql --mode=660 /dev/null {left}")
    assert files_of(toolbox, COPY) == [left]
    assert left in stray_files(toolbox)
    restore(toolbox, moment)
    assert left not in stray_files(toolbox)
    assert marks_in(toolbox, COPY, [code]) == {code}


@pytest.fixture
def cannot_be_restored(toolbox: sql.Session) -> Iterator[str]:
    """Where the data file of the delayed copy belongs there is a folder."""
    path = f"/sql/data/{DELAYED}_1.mdf"
    toolbox.run("IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = %s) EXEC bak.DropCopy %s", (DELAYED, DELAYED))
    shell.on_server(lab.RECOVERY.name, f"mkdir {path}")
    yield path
    shell.on_server(lab.RECOVERY.name, f"rmdir {path}")
    toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")


def test_a_restore_that_fails_says_why(toolbox: sql.Session, cannot_be_restored: str) -> None:
    """SQL Server says it first, and "is terminating abnormally" last. Only that was handed on."""
    with pytest.raises(sql.SqlError, match=re.escape(cannot_be_restored)):
        toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
    run = last_run(toolbox)
    assert run["Outcome"] == "failed"
    assert "The history of the Agent's job has the reason" in str(run["Detail"])


@pytest.mark.usefixtures("cannot_be_restored")
def test_one_copy_that_fails_does_not_stop_the_other(toolbox: sql.Session) -> None:
    """It may do so once. From the next run on it comes last."""
    before = toolbox.value("SELECT MAX(RunId) AS id FROM ops.Run")
    for _ in range(2):
        with pytest.raises(sql.SqlError):
            toolbox.run("EXEC bak.RollDelayedCopies @DelayMin = 0")
    runs = toolbox.rows(
        "SELECT DatabaseName, Outcome FROM ops.Run"
        " WHERE Task = N'delayed copy' AND RunId > %s AND Outcome <> 'running' ORDER BY RunId",
        (before,),
    )
    assert {"DatabaseName": "trade", "Outcome": "succeeded"} in runs
    assert runs[-1] == {"DatabaseName": "service", "Outcome": "failed"}


@pytest.fixture
def waits_at(toolbox: sql.Session, _new_delayed_copy: None) -> dt.datetime:
    """The delayed copy has everything that is in the store. That is how far it has got."""
    toolbox.run("EXEC bak.RollCopyForward %s, '9999-12-31'", (DELAYED,))
    return reached(toolbox)


def reached(toolbox: sql.Session) -> dt.datetime:
    moment: dt.datetime = toolbox.value("SELECT ReachedAt AS at FROM bak.Copy WHERE CopyName = %s", (DELAYED,))
    return moment


@contextmanager
def another_life(toolbox: sql.Session, started_at: dt.datetime, lsn: int) -> Iterator[None]:
    """A log backup of a database that had the same name and nothing else in common."""
    url, moment = f"s3://s3:8333/backups/service/{uuid.uuid4().hex}.trn", started_at.isoformat()[:23]
    toolbox.run(
        "DECLARE @Fork uniqueidentifier = NEWID();"
        " INSERT INTO bak.StoredFile (Url, SizeBytes, DatabaseName, BackupType, ServerName, StartedAt, FinishedAt,"
        " CompleteUntil, FirstLsn, LastLsn, FirstForkId, ForkId, DataBytes)"
        " VALUES (%s, 1, N'service', 'L', N'sql1', %s, %s, %s, %s, %s, @Fork, @Fork, 1)",
        (url, moment, moment, moment, str(lsn), str(lsn + 1)),
    )
    try:
        yield
    finally:
        toolbox.run("DELETE FROM bak.StoredFile WHERE Url = %s", (url,))


HIGHER_THAN_ANY = 10**24


def test_nothing_new_for_a_while_is_not_a_gap(toolbox: sql.Session, waits_at: dt.datetime) -> None:
    """After a power cut the newest backup is hours old, and the store still has some of a database that was replaced.

    Its numbers were higher than today's, and the job took that for a missing piece.
    """
    with another_life(toolbox, waits_at - dt.timedelta(hours=1), HIGHER_THAN_ANY):
        toolbox.run("EXEC bak.RollCopyForward %s, '9999-12-31'", (DELAYED,))
    assert reached(toolbox) == waits_at


@pytest.mark.parametrize("lsn", [1, HIGHER_THAN_ANY])
def test_a_copy_of_a_database_that_was_replaced_does_not_wait_for_ever(
    toolbox: sql.Session, waits_at: dt.datetime, lsn: int
) -> None:
    """Whatever the numbers of the new one are: there are later backups, and this copy cannot go on with them."""
    with (
        another_life(toolbox, waits_at + dt.timedelta(minutes=5), lsn),
        pytest.raises(sql.SqlError, match="none of them continues") as error,
    ):
        toolbox.run("EXEC bak.RollCopyForward %s, '9999-12-31'", (DELAYED,))
    assert error.value.number == 55055


@pytest.fixture
def lost(toolbox: sql.Session) -> Iterator[str]:
    """A small database of this server's own that has a full backup and one of its log, and then is gone."""
    name = "lost_test"
    toolbox.run(f"DROP DATABASE IF EXISTS {name}; CREATE DATABASE {name}; ALTER DATABASE {name} SET RECOVERY FULL")
    toolbox.run(
        "INSERT INTO bak.Policy (DatabaseName, LogEveryMin, FullEveryH, OneEach, Reason)"
        " VALUES (%s, 1440, 744, 0, N'A test')",
        (name,),
    )
    try:
        toolbox.run(f"EXEC {name}.sys.sp_executesql N'CREATE TABLE dbo.Row (Id int NOT NULL)'")
        toolbox.run("EXEC bak.BackupDatabases 'FULL', %s, @StartChain = 1", (name,))
        toolbox.run(f"INSERT INTO {name}.dbo.Row (Id) VALUES (1)")
        toolbox.run("EXEC bak.BackupDatabases 'LOG', %s", (name,))
        toolbox.run(f"DROP DATABASE {name}")
        backups.refresh_catalog()
        yield name
    finally:
        toolbox.run(f"DROP DATABASE IF EXISTS {name}")
        toolbox.run(
            "DELETE FROM bak.Policy WHERE DatabaseName = %s; DELETE FROM bak.Copy WHERE CopyName = %s", (name, name)
        )
        toolbox.run("DELETE FROM ops.Run WHERE DatabaseName = %s", (name,))


@pytest.mark.usefixtures("_no_copy_stays")
def test_a_lost_database_comes_back_and_its_next_backups_can_be_restored_too(lost: str, toolbox: sql.Session) -> None:
    """The first log backup after a restore begins before the split in the database's history and ends after it."""
    toolbox.run("EXEC bak.RestoreLost %s", (lost,))
    assert toolbox.value(f"SELECT COUNT(*) AS n FROM {lost}.dbo.Row") == 1
    with pytest.raises(sql.SqlError) as error:
        toolbox.run("EXEC bak.RestoreLost %s", (lost,))
    assert error.value.number == 55058

    toolbox.run("EXEC bak.BackupDatabases 'FULL', %s, @StartChain = 1", (lost,))
    toolbox.run("WAITFOR DELAY '00:00:01.500'")  # a full backup's end is only known to the second
    toolbox.run(f"INSERT INTO {lost}.dbo.Row (Id) VALUES (2)")
    toolbox.run("WAITFOR DELAY '00:00:00.100'")
    moment = toolbox.value("SELECT SYSDATETIME() AS now")
    toolbox.run("WAITFOR DELAY '00:00:00.100'; EXEC bak.BackupDatabases 'LOG', %s", (lost,))
    backups.refresh_catalog()
    toolbox.run("EXEC bak.CheckChains")
    toolbox.run("EXEC bak.RestoreCopy %s, %s, %s", (lost, COPY, moment.isoformat()[:23]))
    assert toolbox.value(f"SELECT COUNT(*) AS n FROM {COPY}.dbo.Row") == 2


@pytest.mark.usefixtures("_no_copy_stays")
def test_the_job_makes_a_log_backup_when_one_is_due_and_not_before(lost: str, toolbox: sql.Session) -> None:
    """It asks every minute. How often there is something to do stands in bak.Policy."""

    def log_backups() -> int:
        toolbox.run("EXEC bak.BackupDatabases 'LOG'")
        found = "SELECT COUNT(*) AS n FROM msdb.dbo.backupset WHERE database_name = %s AND type = 'L'"
        return int(toolbox.value(found, (lost,)))

    toolbox.run("EXEC bak.RestoreLost %s", (lost,))
    toolbox.run("EXEC bak.BackupDatabases 'LOG', %s", (lost,))
    before = log_backups()
    assert log_backups() == before
    toolbox.run("UPDATE bak.Policy SET LogEveryMin = 1 WHERE DatabaseName = %s", (lost,))
    toolbox.run("WAITFOR DELAY '00:00:31'")  # half a minute early is on time
    assert log_backups() == before + 1


def newest_backup() -> store.StoredFile:
    log_backup()
    return max(store.files("service/"), key=lambda file: file.modified)


def test_two_log_backups_at_the_same_moment_both_work() -> None:
    """The job begins while somebody makes one by hand. SQL Server let one of the two fail, every time."""
    with ThreadPoolExecutor(2) as pool:
        both = [pool.submit(backups.back_up, "LOG", "service") for _ in range(2)]
    assert [one.result() in {replica.name for replica in lab.REPLICAS} for one in both] == [True, True]


def test_a_forgotten_window_does_not_stop_the_log_backups() -> None:
    """Whoever cancels a backup in the middle keeps its turn until the window is closed."""
    with contextlib.ExitStack() as windows:
        for replica in lab.REPLICAS:  # whichever of them makes the backups
            window = windows.enter_context(sql.connect(replica.name, "dba"))
            window.run("EXEC sys.sp_getapplock N'log backup of service', 'Exclusive', 'Session'")
        assert backups.back_up("LOG", "service")


def test_the_backups_are_encrypted() -> None:
    assert "repair".encode("utf-16-le") not in store.read(newest_backup().key, 4_000_000)


@pytest.mark.parametrize("for_good", [False, True], ids=["hide", "destroy"])
def test_the_key_of_the_servers_cannot_take_a_backup_away(for_good: bool) -> None:
    assert store.try_to_delete("sqlserver", newest_backup(), for_good=for_good) is False


def test_nobody_destroys_a_backup_before_its_time() -> None:
    assert store.try_to_delete("operator", newest_backup(), for_good=True) is False


def test_a_bucket_with_a_locked_file_in_it_cannot_be_deleted() -> None:
    """Otherwise the lock on each file would be worth nothing against somebody with the operator's key."""
    operator, bucket = store.client(), f"test-{uuid.uuid4().hex[:12]}"
    until = dt.datetime.now(tz=dt.UTC) + dt.timedelta(seconds=4)
    operator.make_bucket(bucket, object_lock=True)
    file = operator.put_object(bucket, "a", io.BytesIO(b"x"), length=1, retention=Retention(COMPLIANCE, until))
    with pytest.raises(S3Error, match="BucketNotEmpty"):
        operator.remove_bucket(bucket)
    time.sleep(4)
    operator.remove_object(bucket, "a", version_id=file.version_id)
    operator.remove_bucket(bucket)


def test_prune_makes_room_as_soon_as_the_locks_allow_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three files with the names of full backups, which is all that prune looks at, and locks of a few seconds.

    In a store with locks a file can also be hidden. Then it is not listed any more, and nothing is won.
    """
    until = dt.datetime.now(tz=dt.UTC) + dt.timedelta(seconds=5)
    database = f"prune_test_{uuid.uuid4().hex[:8]}"
    names = [f"{database}/2026010{day}/{database}_full_2026010{day}T000000000_sql4.bak" for day in (1, 2, 3)]
    for name in names:
        store.client().put_object(lab.BUCKET, name, io.BytesIO(b"x"), length=1, retention=Retention(COMPLIANCE, until))
    ours = list(store.files(database))
    monkeypatch.setattr(store, "files", lambda: ours)
    monkeypatch.setattr(backups, "refresh_catalog", lambda: None)
    locked = pruning.prune(keep=dt.timedelta(0))
    assert (locked.deleted, locked.locked, locked.kept) == (0, 2, 3)
    time.sleep(5)
    assert pruning.prune(keep=dt.timedelta(0)).deleted == 2
    monkeypatch.undo()
    assert [file.key for file in store.files(database, with_hidden=True)] == names[2:]
    assert store.try_to_delete("operator", ours[2], for_good=True)


def test_a_backup_that_fails_is_written_down_and_the_reason_comes_through() -> None:
    with sql.connect(lab.RECOVERY.name, "dba") as toolbox:
        # dwh's policy has no log backups, and dba is in simple recovery: SQL Server refuses.
        with pytest.raises(sql.SqlError, match="recovery model is SIMPLE"):
            toolbox.run("EXEC bak.BackupDatabases 'LOG', N'dba'")
        run = toolbox.rows(
            "SELECT TOP (1) Outcome, Detail FROM ops.Run WHERE Task = N'backup log' ORDER BY RunId DESC"
        )[0]
    assert run["Outcome"] == "failed"
