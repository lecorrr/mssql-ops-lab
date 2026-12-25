"""Who changed what, and whether everybody who has to get in still would after a failover."""

import datetime as dt
import secrets as random_text
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest

from opslab import databases, lab, sql, vault


@pytest.fixture
def stranger(toolbox: sql.Session) -> Iterator[str]:
    """A login that somebody made by hand, on one server only."""
    name = f"stranger_{uuid.uuid4().hex[:8]}"
    toolbox.run(f"CREATE LOGIN {name} WITH PASSWORD = '{random_text.token_urlsafe(24)}aA1!'")
    yield name
    toolbox.run(f"DROP LOGIN {name}")


def changes(toolbox: sql.Session, since: dt.datetime, word: str) -> list[sql.Row]:
    """The audit writes its file at most a second later."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        found = toolbox.rows("EXEC sec.ShowChanges %s", (since.isoformat()[:19],))
        matching = [row for row in found if word in f"{row['ObjectName']} {row['Statement']}"]
        if matching:
            return matching
        time.sleep(0.5)
    return []


def test_a_new_login_is_written_down_without_its_password(toolbox: sql.Session, stranger: str) -> None:
    since = toolbox.value("SELECT DATEADD(MINUTE, -1, SYSUTCDATETIME()) AS since")
    entry = changes(toolbox, since, stranger)[-1]
    assert (entry["Action"], entry["LoginName"], entry["Succeeded"]) == ("CREATE", sql.ADMINISTRATOR, "yes")
    assert "aA1!" not in entry["Statement"]
    assert "******" in entry["Statement"]


def test_a_change_is_written_down_even_if_it_was_rolled_back(toolbox: sql.Session) -> None:
    since = toolbox.value("SELECT SYSUTCDATETIME() AS since")
    name = f"Gone_{uuid.uuid4().hex[:8]}"
    toolbox.run(f"BEGIN TRANSACTION; CREATE TABLE dbo.{name} (Id int); ROLLBACK")
    assert [entry["Action"] for entry in changes(toolbox, since, name)] == ["CREATE"]


def test_reading_is_not_written_down(toolbox: sql.Session) -> None:
    """The monitoring reads all day, and that would push the changes out of the audit's files."""
    since = toolbox.value("SELECT SYSUTCDATETIME() AS since")
    toolbox.rows("SELECT wait_type FROM sys.dm_os_wait_stats")
    name = f"Later_{uuid.uuid4().hex[:8]}"
    toolbox.run(f"CREATE TABLE dbo.{name} (Id int); DROP TABLE dbo.{name}")
    assert changes(toolbox, since, name)
    written = {entry["Action"] for entry in toolbox.rows("EXEC sec.ShowChanges %s", (since.isoformat()[:19],))}
    assert "VIEW SERVER STATE" not in written


def test_a_failed_login_is_written_down(toolbox: sql.Session, monkeypatch: pytest.MonkeyPatch) -> None:
    since = toolbox.value("SELECT SYSUTCDATETIME() AS since")
    name = f"nobody_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(vault, "password", lambda _: "wrong")
    with pytest.raises(sql.SqlError) as error, sql.connect(lab.RECOVERY.name, user=name):
        pass
    assert error.value.number == 18456
    monkeypatch.undo()
    entry = changes(toolbox, since, name)[0]
    assert (entry["Action"], entry["Succeeded"]) == ("LOGIN FAILED", "no")


def test_a_user_without_a_login_is_found_before_the_failover(toolbox: sql.Session) -> None:
    toolbox.run("EXEC sec.CheckUsers")
    name = f"orphan_{uuid.uuid4().hex[:8]}"
    # A login that lives only as long as it takes to make a user for it.
    toolbox.run(f"CREATE LOGIN {name} WITH PASSWORD = '{random_text.token_urlsafe(24)}aA1!'")
    toolbox.run(f"CREATE USER {name} FOR LOGIN {name}")
    toolbox.run(f"DROP LOGIN {name}")
    try:
        with pytest.raises(sql.SqlError, match=f"dba.{name}") as error:
            toolbox.run("EXEC sec.CheckUsers")
        assert error.value.number == 55081
    finally:
        toolbox.run(f"DROP USER {name}")
    toolbox.run("EXEC sec.CheckUsers")


def test_a_copy_that_is_dropped_in_the_middle_of_the_check_does_not_matter(toolbox: sql.Session) -> None:
    """Restored copies come and go. The job failed when one went at the wrong moment, and its line stayed 'running'."""

    def check() -> str:
        with sql.connect(lab.RECOVERY.name, "dba") as session:
            session.run("EXEC sec.CheckUsers")
            return str(
                session.value("SELECT TOP (1) Detail FROM ops.Run WHERE Task LIKE N'users%' ORDER BY RunId DESC")
            )

    names = [f"copy_{uuid.uuid4().hex[:8]}" for _ in range(2)]
    try:
        for name in names:
            toolbox.run(f"CREATE DATABASE {name}")
        # The check goes by their numbers.
        stays, goes = sorted(names, key=lambda name: int(toolbox.value("SELECT DB_ID(%s)", (name,))))
        with ThreadPoolExecutor(1) as pool, sql.connect(lab.RECOVERY.name, stays) as holder:
            holder.run("BEGIN TRANSACTION; CREATE USER somebody WITHOUT LOGIN")
            checking = pool.submit(check)
            waiting = "SELECT COUNT(*) FROM sys.dm_exec_requests WHERE blocking_session_id = @@SPID"
            deadline = time.monotonic() + 20
            while not holder.value(waiting):
                assert time.monotonic() < deadline, "the check never came to the first of the two"
                time.sleep(0.1)
            toolbox.run(f"DROP DATABASE {goes}")
            holder.run("ROLLBACK")
            detail = checking.result(timeout=30)
        assert goes in detail
        assert stays not in detail
    finally:
        for name in names:
            toolbox.run(f"DROP DATABASE IF EXISTS {name}")


def test_all_replicas_know_the_same_logins() -> None:
    def checksum(server: str) -> int:
        with sql.connect(server, "dba") as session:
            return int(session.value("SELECT Value FROM sec.LoginChecksum"))

    assert len(set(databases.everywhere(checksum, lab.REPLICAS).values())) == 1


def test_the_checksum_goes_by_names_and_not_by_the_numbers_of_one_server(toolbox: sql.Session, stranger: str) -> None:
    """After a group was dropped and made again, its number differs from replica to replica, and its name does not."""
    name = f"friend_{uuid.uuid4().hex[:8]}"
    password, sid = random_text.token_urlsafe(24) + "aA1!", f"0x{uuid.uuid4().hex}"
    checksums, numbers = set(), set()
    for _ in range(2):
        toolbox.run(f"CREATE LOGIN {name} WITH PASSWORD = '{password}', SID = {sid}")
        toolbox.run(f"EXEC master.sys.sp_executesql N'GRANT IMPERSONATE ON LOGIN::{name} TO {stranger}'")
        checksums.add(toolbox.value("SELECT Value FROM sec.LoginChecksum"))
        numbers.add(toolbox.value("SELECT SUSER_ID(%s)", (name,)))
        toolbox.run(f"EXEC master.sys.sp_executesql N'REVOKE IMPERSONATE ON LOGIN::{name} TO {stranger}'")
        toolbox.run(f"DROP LOGIN {name}")
    assert len(numbers) == 2
    assert len(checksums) == 1


def test_one_more_login_changes_the_checksum(toolbox: sql.Session, request: pytest.FixtureRequest) -> None:
    before = toolbox.value("SELECT Value FROM sec.LoginChecksum")
    request.getfixturevalue("stranger")
    assert toolbox.value("SELECT Value FROM sec.LoginChecksum") != before
