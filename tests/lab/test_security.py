"""Who changed what, and whether everybody who has to get in still would after a failover."""

import datetime as dt
import secrets as random_text
import time
import uuid
from collections.abc import Iterator

import pytest

from opslab import lab, sql, vault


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
