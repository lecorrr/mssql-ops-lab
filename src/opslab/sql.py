"""Talks to SQL Server. Connections are encrypted and the server's certificate is checked."""

import contextlib
import os
import re
import socket
import threading
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from opslab import lab, vault
from opslab.errors import LabError

# FreeTDS reads its settings when the driver is loaded, so this has to come before the import.
os.environ["FREETDSCONF"] = str(lab.SECRETS / "pki" / "freetds.conf")

import pymssql
from pymssql import _mssql

type Row = dict[str, Any]
type Value = str | int | float | bytes | bool | None

ADMINISTRATOR = "lab_dba"
BATCH_END = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)
VARIABLE = re.compile(r"\$\((\w+)\)")

# Before it waits for an answer the driver says on which socket, and says it to the thread that asks.
_LINE = threading.local()
pymssql.set_wait_callback(lambda descriptor: setattr(_LINE, "descriptor", descriptor))


class SqlError(LabError):
    """An error that SQL Server raised. The number says which."""

    def __init__(self, number: int, text: str) -> None:
        super().__init__(f"SQL Server error {number}: {text}")
        self.number = number
        self.text = text


class Session:
    """One connection. Every statement commits by itself unless it opens a transaction."""

    def __init__(self, connection: Any, descriptor: int) -> None:
        self._connection = connection
        self._descriptor = descriptor
        self._asking = threading.Lock()
        self.messages: list[str] = []
        connection._conn.set_msghandler(self._keep_message)

    def _keep_message(self, _state: int, severity: int, _server: str, _procedure: str, _line: int, text: bytes) -> None:
        # 5701 and 5703, "Changed database context" and "Changed language", come with every connection.
        if severity < 11 and not text.startswith(b"Changed "):
            self.messages.append(text.decode("utf-8", errors="replace"))

    def rows(self, statement: str, parameters: Sequence[Value] = ()) -> list[Row]:
        """The rows of the last result. Statements before it may return none."""
        if threading.current_thread() is not threading.main_thread():
            return self._ask(statement, parameters)
        # Ctrl+C is an exception in the main thread. If that one waited, it would come up after the statement, or in
        # _keep_message, and the driver throws away what is raised there. So another thread waits.
        with ThreadPoolExecutor(max_workers=1) as waiter:
            try:
                return waiter.submit(self._ask, statement, parameters).result()
            except KeyboardInterrupt:
                self._hang_up()
                raise

    def _hang_up(self) -> None:
        """SQL Server notices, and rolls back what it was doing. Whoever waits for the answer gets an error."""
        with contextlib.suppress(OSError), socket.socket(fileno=os.dup(self._descriptor)) as line:
            line.shutdown(socket.SHUT_RDWR)  # An error means that it was dead already.

    def _ask(self, statement: str, parameters: Sequence[Value]) -> list[Row]:
        with self._asking, self._connection.cursor() as cursor:
            try:
                # Without parameters there has to be no second argument at all. The driver takes None for one that is
                # NULL, and writes it wherever the statement has a %s of its own.
                cursor.execute(statement, *([tuple(parameters)] if parameters else []))
                found: list[Row] = []
                while True:
                    if cursor.description:
                        names = [column[0] or f"column{number}" for number, column in enumerate(cursor.description)]
                        found = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
                    if not cursor.nextset():
                        return found
            except pymssql.Error as error:
                raise _translate(error) from error

    def close(self) -> None:
        # After a Ctrl+C the other thread may still be in the driver, which crashes if its connection goes away.
        with self._asking:
            self._connection.close()

    def run(self, statement: str, parameters: Sequence[Value] = ()) -> None:
        self.rows(statement, parameters)

    def value(self, statement: str, parameters: Sequence[Value] = ()) -> Any:
        found = self.rows(statement, parameters)
        if len(found) != 1:
            raise LabError(f"Expected one row and got {len(found)} from: {statement}")
        return next(iter(found[0].values()))

    def script(self, path: Path, variables: Mapping[str, str] | None = None) -> None:
        """Runs a file the way sqlcmd would: batches end with GO, and $(NAME) is a variable."""
        for batch in batches(path.read_text(encoding="utf-8"), variables or {}):
            try:
                self.run(batch)
            except SqlError as error:
                raise SqlError(error.number, f"{error.text} (in {path.name})") from error


def batches(text: str, variables: Mapping[str, str]) -> list[str]:
    missing = {name for name in VARIABLE.findall(text) if name not in variables}
    if missing:
        raise LabError(f"The script needs a value for: {', '.join(sorted(missing))}")
    filled = VARIABLE.sub(lambda match: variables[match[1]], text)
    return [batch for batch in BATCH_END.split(filled) if batch.strip()]


def _translate(error: Exception) -> SqlError:
    # A failed login has its number and its text one level deeper than any other error.
    details = error.args[0] if error.args and isinstance(error.args[0], tuple) else error.args
    number = details[0] if details and isinstance(details[0], int) else 0
    message = details[1] if len(details) > 1 else str(error)
    if isinstance(message, bytes):
        message = message.decode("utf-8", errors="replace")
    # The driver adds lines of its own to every message. If no server has answered there is nothing but them.
    from_server = re.sub(r"DB-Lib error message .*", "", message, flags=re.DOTALL).strip()
    from_driver = [line for line in message.splitlines() if line and not line.startswith("DB-Lib error message")]
    return SqlError(number, from_server or next(iter(from_driver), message))


@contextmanager
def connect(  # noqa: PLR0913 - what a connection string has
    server: str,
    database: str = "master",
    *,
    user: str = ADMINISTRATOR,
    timeout_s: int = 300,
    login_timeout_s: int = 10,
    read_only: bool = False,
    name: str = "opslab",
) -> Iterator[Session]:
    """read_only sends the connection to a secondary replica, if it goes to the listener."""
    _LINE.descriptor = None
    try:
        connection = pymssql.connect(
            server=lab.machine(server).address,
            port=str(lab.SQL_PORT),
            user=user,
            password=vault.password(user),
            database=database,
            timeout=timeout_s,
            login_timeout=login_timeout_s,
            read_only=read_only,
            autocommit=True,
            appname=name,
        )
    except (pymssql.Error, _mssql.MSSQLException) as error:
        # The second kind is the driver's own. It lets that out if the connection dies at the very end of the login.
        raise _translate(error) from error
    with contextlib.closing(Session(connection, _LINE.descriptor)) as session:
        yield session
