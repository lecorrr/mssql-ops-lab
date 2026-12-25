"""Backups and restores, from the primary's data to a copy on another server, through the real store."""

import datetime as dt
import io
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from minio.commonconfig import COMPLIANCE
from minio.error import S3Error
from minio.retention import Retention

from opslab import backups, lab, sql, store


def log_backup() -> str:
    server = backups.back_up("LOG", "service")
    backups.refresh_catalog()
    return server


def test_an_empty_list_does_not_empty_the_catalog(toolbox: sql.Session) -> None:
    with pytest.raises(sql.SqlError) as error:
        toolbox.run("EXEC bak.SyncCatalog N'[]'")
    assert error.value.number == 55042


def last_run(toolbox: sql.Session) -> sql.Row:
    return toolbox.rows(
        "SELECT TOP (1) RunId, Outcome, Detail FROM ops.Run WHERE Task = N'delayed copy' AND DatabaseName = N'service'"
        " ORDER BY RunId DESC"
    )[0]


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


def test_a_backup_that_fails_is_written_down_and_the_reason_comes_through() -> None:
    with sql.connect(lab.RECOVERY.name, "dba") as toolbox:
        # dwh's policy has no log backups, and dba is in simple recovery: SQL Server refuses.
        with pytest.raises(sql.SqlError, match="recovery model is SIMPLE"):
            toolbox.run("EXEC bak.BackupDatabases 'LOG', N'dba'")
        run = toolbox.rows(
            "SELECT TOP (1) Outcome, Detail FROM ops.Run WHERE Task = N'backup log' ORDER BY RunId DESC"
        )[0]
    assert run["Outcome"] == "failed"
