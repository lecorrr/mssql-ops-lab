"""Scripts are cut into batches the way sqlcmd does it, and an error keeps the number that SQL Server gave it."""

import contextlib
import signal
import socket
import threading
from collections.abc import Iterator
from types import SimpleNamespace

import pymssql
import pytest
from pymssql import _mssql

from opslab import sql, vault
from opslab.errors import LabError


def test_batches_end_where_a_line_says_go() -> None:
    text = "SELECT 1\nGO\n  go  \nSELECT 'GO' -- GO is not alone here\n\nGO\n"
    assert [batch.strip() for batch in sql.batches(text, {})] == ["SELECT 1", "SELECT 'GO' -- GO is not alone here"]


def test_a_variable_gets_its_value_everywhere() -> None:
    assert sql.batches("SELECT $(A), '$(A)', $(B)", {"A": "1", "B": "$(A)"}) == ["SELECT 1, '1', $(A)"]


def test_a_variable_without_a_value_is_refused() -> None:
    with pytest.raises(LabError, match="The script needs a value for: DAYS, SHOPS"):
        sql.batches("SELECT $(SHOPS), $(ITEMS), $(DAYS)", {"ITEMS": "1"})


@pytest.mark.parametrize(
    ("raised", "number", "text"),
    [
        # As pymssql raises them: a statement that fails, a login that fails, and a server that is not there.
        (
            (547, b"The INSERT statement conflicted.DB-Lib error message 20018, severity 16:\nGeneral\n"),
            547,
            "The INSERT statement conflicted.",
        ),
        (
            ((18456, b"Login failed for user 'x'.DB-Lib error message 20002, severity 9:\n"),),
            18456,
            "Login failed for user 'x'.",
        ),
        (
            (20009, b"DB-Lib error message 20009, severity 9:\nUnable to connect: server is unavailable\n"),
            20009,
            "Unable to connect: server is unavailable",
        ),
        (("The connection failed for an unknown reason.",), 0, "The connection failed for an unknown reason."),
    ],
)
def test_an_error_keeps_its_number_and_loses_the_drivers_words(
    raised: tuple[object, ...], number: int, text: str
) -> None:
    error = sql._translate(Exception(*raised))
    assert (error.number, error.text) == (number, text)


def test_a_connection_that_dies_at_the_end_of_the_login_is_an_error_like_any_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The driver has another kind of error there. In a failover, a cashier who met it would have stopped working."""

    def dies(**_: object) -> None:
        text = b"DB-Lib error message 20017, severity 9:\nUnexpected EOF from the server\n"
        raise _mssql.MSSQLDatabaseException((20017, text))

    monkeypatch.setattr(pymssql, "connect", dies)
    monkeypatch.setattr(vault, "password", lambda _: "not needed")
    with pytest.raises(sql.SqlError, match="Unexpected EOF from the server") as error, sql.connect("sql1"):
        pytest.fail("there is no connection")
    assert error.value.number == 20017


@pytest.fixture
def ctrl_c() -> Iterator[None]:
    """A script that starts the tests in the background makes everything below it deaf to Ctrl+C."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


@pytest.mark.usefixtures("ctrl_c")
def test_an_interrupted_statement_is_hung_up() -> None:
    """The driver waits in C, and loses what is raised in its callback. `make up` went on for five minutes that way."""
    ours, theirs = socket.socketpair()
    ours.settimeout(5)
    hung_up, closed = threading.Event(), threading.Event()
    too_early: list[bool] = []

    class Cursor:
        description = None

        def execute(self, _: str) -> None:
            with contextlib.suppress(KeyboardInterrupt):  # as the driver does it
                signal.pthread_kill(threading.main_thread().ident or 0, signal.SIGINT)
            if ours.recv(1) == b"":
                hung_up.set()
            too_early.append(closed.wait(0.2))  # The driver is still at work here.
            raise pymssql.OperationalError(20004, b"Read from the server failed")

    connection = SimpleNamespace(
        cursor=lambda: contextlib.nullcontext(Cursor()),
        close=closed.set,
        _conn=SimpleNamespace(set_msghandler=lambda _: None),
    )
    with (
        ours,
        theirs,
        pytest.raises(KeyboardInterrupt),
        contextlib.closing(sql.Session(connection, ours.fileno())) as session,
    ):
        session.run("WAITFOR DELAY '01:00:00'")
    assert hung_up.is_set()
    assert closed.is_set()
    assert too_early == [False]
