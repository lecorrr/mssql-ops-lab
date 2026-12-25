"""Builds the whole lab in the order in which one thing needs another.

Everything looks first whether it is there already. So a run that broke in the middle is simply started again, and
after a change in the repository the same command brings the lab up to date.
"""

import time
from collections.abc import Callable, Collection

from opslab import (
    backups,
    catalog,
    clocks,
    cluster,
    console,
    databases,
    history,
    install,
    lab,
    monitoring,
    packages,
    replication,
    room,
    servers,
    sql,
    store,
    vault,
    warehouse,
)
from opslab.errors import LabError

# Images and packages take 7 GiB, the servers 6 and their databases 11 in the small size. Then backups and logs grow.
DISK_GIB = 30


def everything(scale: str) -> None:
    steps: list[tuple[str, Callable[[], object]]] = [
        ("is there room for it?", is_there_room),
        ("Microsoft's packages", packages.fetch_all),
        ("passwords, keys and certificates", vault.create),
        ("four servers and the store", start_servers),
        ("SQL Server, the cluster and the group", _install),
        ("the toolbox on every server", lambda: databases.everywhere(databases.deploy_toolbox, lab.SERVERS)),
        ("the service centre's database", _service),
        (f"the trade system's database ({history.SCALES[scale].text})", lambda: _trade(scale)),
        ("the website's copy of the orders", _website),
        ("the warehouse", _warehouse),
        ("the first backup of everything", _first_backups),
        ("monitoring", monitoring.start),
    ]
    began = time.monotonic()
    for number, (text, work) in enumerate(steps, 1):
        console.say(f"\n[{number}/{len(steps)}] {text}")
        step_began = time.monotonic()
        work()
        console.say(f"      {time.monotonic() - step_began:.0f} s")
    console.say(
        f"\nThe lab is up after {(time.monotonic() - began) / 60:.0f} minutes."
        " make status shows it, make verify checks it."
    )


def is_there_room() -> None:
    """The second time most of the lab is on the disk already, and what is missing is little."""
    room.check(room.GOES_ON_GIB if servers.exist() else DISK_GIB)


def expect_nothing_lost(there: Collection[str]) -> None:
    """Somebody whose servers have burned down types what has always built the lab.

    That would make new databases with nothing in them, and from then on the newest backups in the store are theirs.
    So it is refused, unless the servers still have the databases.
    """
    saved = {backup["database"] for backup in catalog.read() if backup["kind"] == "full"}
    if lost := [name for name in lab.GROUP_DATABASES if name in saved and name not in there]:
        raise LabError(
            f"No server has {' or '.join(lost)}, and the store has backups. If the servers were lost, bring them back "
            "with: opslab recover from-store. If this should be a new lab, delete the old one first: make purge"
        )


def servers_only() -> None:
    """The servers with their settings, logins and jobs, but no databases. After a change under infra/ or db/dba."""
    start_servers()
    _install()
    databases.everywhere(databases.deploy_toolbox, lab.SERVERS)


def start_servers() -> None:
    store.start()
    if store.prepare():
        console.say(f"made the bucket '{lab.BUCKET}'. Nothing in it can be deleted for {store.LOCK_DAYS} day")
    elif not servers.exist():
        expect_nothing_lost(there=())
    servers.start([server.name for server in lab.SERVERS])


def _install() -> None:
    install.show()
    cluster.wait_for_primary(timeout_s=300)
    clocks.put_right()


def _service() -> None:
    # The servers can be there and have nothing, when somebody has stopped bringing them back halfway.
    expect_nothing_lost(there=databases_of_the_replicas())
    databases.deploy_group_database("service")


def databases_of_the_replicas() -> set[str]:
    def names(server: str) -> list[str]:
        with sql.connect(server) as session:
            return [row["name"] for row in session.rows("SELECT name FROM sys.databases")]

    return {name for found in databases.everywhere(names, lab.REPLICAS).values() for name in found}


def _trade(scale: str) -> None:
    if history.is_finished(lab.LISTENER.name):
        databases.deploy_group_database(history.DATABASE)
    else:
        history.load(history.SCALES[scale])


def _website() -> None:
    replication.deploy()
    replication.wait_until_equal()


def _warehouse() -> None:
    warehouse.deploy()
    warehouse.load()
    warehouse.run_every_five_minutes(on=True)


def _first_backups() -> None:
    backups.refresh_catalog()
    if backups.too_old():
        backups.back_up_everything()
