"""Makes the trade system's database: its tables, the history of a made-up chain of shops, and two more copies."""

import time
from dataclasses import dataclass

from opslab import backups, console, databases, lab, onec, sql
from opslab.errors import LabError

DATABASE = "trade"
SCRIPT = databases.FOLDER / DATABASE / "history.sql"


@dataclass(frozen=True)
class Scale:
    """How large the history is. An average shop has this many receipts on an ordinary day."""

    shops: int
    items: int
    days: int
    receipts: int
    text: str


SCALES = {
    "tiny": Scale(6, 500, 40, 20, "a few megabytes, for tests"),
    "small": Scale(60, 6000, 120, 30, "1.6 million movements, about 0.7 GB"),
    "year": Scale(60, 10_000, 365, 60, "10 million movements, about 4 GB on each of the three replicas"),
}


def load(scale: Scale, *, replace: bool = False) -> None:
    there = [server for server, found in databases.everywhere(is_finished, lab.REPLICAS).items() if found]
    if there and not replace:
        raise LabError(
            f"{DATABASE} is there already, on {', '.join(there)}. --replace makes a new one and drops this one."
        )
    # Also what a load has left behind that broke off.
    databases.remove_group_database(DATABASE)
    primary = lab.LISTENER.name
    began = time.monotonic()
    databases.create(primary, DATABASE)
    databases.migrate(primary, DATABASE)
    with sql.connect(primary, DATABASE, timeout_s=7200) as session:
        session.script(
            SCRIPT,
            {
                "SHOPS": str(scale.shops),
                "ITEMS": str(scale.items),
                "DAYS": str(scale.days),
                "RECEIPTS": str(scale.receipts),
            },
        )
        onec.write(session)
        session.run("CHECKPOINT")
    console.say(f"history: {time.monotonic() - began:.0f} s")
    # From here on every change is kept: full recovery, a backup that a chain can begin with, and two more copies.
    with sql.connect(primary) as session:
        session.run(f"ALTER DATABASE {DATABASE} SET RECOVERY FULL")
    began = time.monotonic()
    databases.deploy_group_database(DATABASE)
    console.say(f"backup and two more replicas: {time.monotonic() - began:.0f} s")
    backups.refresh_catalog()


def is_finished(server: str) -> bool:
    """Whether this server has the database with its whole history. The group may not have it yet.

    A new one is in simple recovery (db/create/trade.sql), and the last step of a load ends that. So nobody has ever
    worked with a database that still has it, and any other one may be the last copy of something.
    """
    with sql.connect(server) as session:
        query = "SELECT COUNT(*) FROM sys.databases WHERE name = %s AND recovery_model_desc <> N'SIMPLE'"
        return bool(session.value(query, (DATABASE,)))
