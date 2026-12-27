"""The connection to SQL Server that everything else here is built on."""

import signal
import subprocess
import sys
import uuid
from collections.abc import Iterator

import pytest

from opslab import lab, monitoring, sql
from opslab.errors import LabError


@pytest.fixture(scope="module")
def session() -> Iterator[sql.Session]:
    with sql.connect(lab.RECOVERY.name) as opened:
        yield opened


def test_a_statement_without_parameters_goes_out_as_it_is(session: sql.Session) -> None:
    # The driver takes None for one parameter, and writes NULL wherever a text says %s.
    assert session.value("SELECT 'a %s c' AS text") == "a %s c"
    assert session.value("SELECT FORMATMESSAGE('%s of %d', 'one', 2) AS text") == "one of 2"


def test_values_go_out_as_parameters(session: sql.Session) -> None:
    text = "it's 100 % ? %s"
    row = session.rows("SELECT %s AS text, %s AS number, %s AS nothing", (text, 5, None))[0]
    assert row == {"text": text, "number": 5, "nothing": None}


def test_ukrainian_text_survives_both_ways(session: sql.Session) -> None:
    assert session.value("SELECT %s AS text", ("Їжак, ґанок і є",)) == "Їжак, ґанок і є"


def test_an_error_carries_its_number(session: sql.Session) -> None:
    with pytest.raises(sql.SqlError, match="Divide by zero") as error:
        session.run("SELECT 1 / 0 AS nothing")
    assert error.value.number == 8134


def test_messages_of_the_server_are_kept(session: sql.Session) -> None:
    session.run("PRINT N'changed: щось'")
    assert session.messages[-1] == "changed: щось"


def test_value_wants_exactly_one_row(session: sql.Session) -> None:
    with pytest.raises(LabError, match="Expected one row and got 0"):
        session.value("SELECT 1 AS one WHERE 1 = 0")


@pytest.mark.parametrize(
    "work",
    [
        "RAISERROR('one more', 0, 1) WITH NOWAIT; WAITFOR DELAY '00:00:00.100'",  # each message comes to the program
        "SET @Number += 1",  # and here nothing does
    ],
)
def test_ctrl_c_ends_a_statement_here_and_on_the_server(session: sql.Session, work: str) -> None:
    name = f"interrupted {uuid.uuid4().hex[:8]}"
    program = f"""
import signal
from opslab import sql
# Below a script in the background nobody hears Ctrl+C.
signal.signal(signal.SIGINT, signal.default_int_handler)
with sql.connect({lab.RECOVERY.name!r}, name={name!r}) as session:
    session.run("DECLARE @Number bigint = 0; WHILE 1 = 1 BEGIN {work}; END")
"""
    works = "SELECT COUNT(*) AS n FROM sys.dm_exec_sessions WHERE program_name = %s AND status = 'running'"
    with subprocess.Popen([sys.executable, "-c", program], stderr=subprocess.PIPE, text=True) as running:
        try:
            monitoring.wait_for("the statement", lambda: session.value(works, (name,)) == 1, timeout_s=10, every_s=0.2)
            running.send_signal(signal.SIGINT)
            _, errors = running.communicate(timeout=5)
        finally:
            running.kill()  # Or the end of the block would wait for a program that has not listened.
    assert errors.splitlines()[-1] == "KeyboardInterrupt"
    assert "Exception ignored" not in errors
    monitoring.wait_for("its end", lambda: session.value(works, (name,)) == 0, timeout_s=10, every_s=0.2)
