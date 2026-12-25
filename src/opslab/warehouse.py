"""The warehouse on the recovery server, filled by packages of Integration Services."""

import base64
import csv
import datetime as dt
import io
import re
from collections.abc import Sequence
from decimal import Decimal

from opslab import databases, lab, shell, sql
from opslab.errors import LabError

DATABASE = "dwh"
SERVICE = lab.WAREHOUSE_SERVICE
INBOX = "/srv/etl/inbox"
# What a price list looks like that somebody saved from Excel in Ukraine.
ENCODING = "cp1251"

# Both by month. What is in the warehouse, and how far the load has read for that:
LOADED = """
SELECT CONVERT(char(7), S.SoldOn, 126) AS month, COUNT_BIG(*) AS lines, SUM(S.Amount) AS amount, L.UpToVersion AS up_to
FROM fact.Sale AS S
CROSS JOIN (
    SELECT TOP (1) UpToVersion FROM etl.Run WHERE Package = 'Sales' AND Outcome = 'succeeded' ORDER BY RunId DESC
) AS L
GROUP BY CONVERT(char(7), S.SoldOn, 126), L.UpToVersion
"""
# The trade system's own register of sales, without the receipts that came or changed after that.
SOLD = """
SELECT CONVERT(char(7), DATEADD(YEAR, -2000, S._Period), 126) AS month, COUNT_BIG(*) AS lines, SUM(S._Fld84) AS amount
FROM dbo._AccumRg80 AS S
WHERE NOT EXISTS (
    SELECT 1 FROM dbo._Document40 AS D
    WHERE D._IDRRef = S._RecorderRRef AND D._Version >= CONVERT(binary(8), CONVERT(bigint, %s))
)
GROUP BY CONVERT(char(7), DATEADD(YEAR, -2000, S._Period), 126)
"""


def deploy() -> None:
    databases.create(lab.RECOVERY.name, DATABASE)
    databases.migrate(lab.RECOVERY.name, DATABASE)


def load() -> None:
    """Runs all packages now. If one of them fails the others still run, and then the error is raised."""
    try:
        shell.on_server(lab.RECOVERY.name, f"systemctl start {SERVICE}", timeout_s=1800)
    except LabError as error:
        journal = shell.on_server(lab.RECOVERY.name, f"journalctl --unit {SERVICE} --lines 40 --output cat")
        raise LabError(f"A package failed. The end of its journal:\n{journal}") from error


def run_every_five_minutes(on: bool) -> None:
    shell.on_server(lab.RECOVERY.name, f"systemctl {'enable' if on else 'disable'} --now warehouse-load.timer")


def differences() -> dict[str, tuple[Decimal, Decimal]]:
    """The months in which the warehouse and the trade system's own register of sales disagree, with both amounts.

    People may go on selling: what the last load could not see yet does not count. Only a sale that was cancelled since
    then does, because its lines are still here.
    """
    with sql.connect(lab.RECOVERY.name, DATABASE) as session:
        loaded = session.rows(LOADED)
    with sql.connect(lab.LISTENER.name, "trade") as session:
        sold = session.rows(SOLD, (loaded[0]["up_to"] if loaded else 0,))
    copy, source = ({row["month"]: (row["lines"], row["amount"]) for row in rows} for rows in (loaded, sold))
    nothing = (0, Decimal(0))
    return {
        month: (source.get(month, nothing)[1], copy.get(month, nothing)[1])
        for month in sorted(source.keys() | copy.keys())
        if source.get(month) != copy.get(month)
    }


def load_and_compare() -> None:
    """Without a load first, a warehouse that gets nothing any more would agree with what it has seen last."""
    load()
    if wrong := differences():
        each = ", ".join(f"{month}: {copy} instead of {source}" for month, (source, copy) in wrong.items())
        raise LabError(f"The warehouse does not agree with the trade system. {each}")


def price_list(rows: Sequence[tuple[str, str, Decimal, dt.date]]) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Article", "Name", "Price", "ValidFrom"])
    for article, name, price, valid_from in rows:
        writer.writerow([article, name, str(price).replace(".", ","), valid_from.strftime("%d.%m.%Y")])
    return text.getvalue().encode(ENCODING)


def receive(name: str, content: bytes) -> None:
    """Puts a file into the inbox, where the next run finds it. It gets its last name when it is complete."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.csv", name):
        raise LabError(f"Not a name for a price list: {name}")
    path = f"{INBOX}/{name}"
    script = f"base64 --decode > {path}.part && chown etl {path}.part && mv {path}.part {path}"
    shell.on_server(lab.RECOVERY.name, script, stdin=base64.b64encode(content).decode())
