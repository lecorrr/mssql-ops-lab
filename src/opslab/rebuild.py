"""When the cluster cannot help itself: one server that goes on alone, or none at all, and the way back to three.

With two of three servers missing the cluster has no majority and decides nothing, which is right. Making the last one
the primary by hand with FORCE_FAILOVER_ALLOW_DATA_LOSS was tried here: the replica got the role, and its databases
never opened. They waited for something that needs the other two. So the databases leave the group instead.
"""

import contextlib
import datetime as dt
import json
from collections.abc import Callable, Sequence

from opslab import (
    backups,
    catalog,
    cluster,
    databases,
    group,
    install,
    lab,
    packages,
    replication,
    servers,
    shell,
    sql,
    store,
    vault,
    warehouse,
)
from opslab.errors import LabError

READY = """
SELECT D.database_name AS name, D.is_failover_ready AS ready
FROM sys.dm_hadr_database_replica_cluster_states AS D
INNER JOIN sys.dm_hadr_availability_replica_cluster_states AS R ON R.replica_id = D.replica_id
WHERE R.replica_server_name = @@SERVERNAME
"""
STATES = "SELECT name, state_desc AS state FROM sys.databases"
OPEN_FOR_WORK = """
SELECT name, IIF(group_database_id IS NULL, 0, 1) AS in_the_group
FROM sys.databases
WHERE state_desc = 'ONLINE' AND (group_database_id IS NULL OR sys.fn_hadr_is_primary_replica(name) = 1)
"""
CLUSTER = "pacemaker corosync"
CLUSTER_OFF = f"systemctl disable --now {CLUSTER}"


def go_on_alone(server: str, *, accept_loss: bool = False) -> list[str]:
    """Makes the last server work without the others. Returns the databases that it now has for itself.

    Only for when the others are off and stay off. Two of them that come back are a majority, and they would start
    selling with the same address and without anything that has happened here since.

    To open a large database can take long. When that was interrupted, a second call goes on with what is still closed.
    """
    if awake := [replica.name for replica in lab.REPLICAS if replica.name != server and _answers(replica.name)]:
        raise LabError(f"{' and '.join(awake)} still answers. Switch it off first, or there will be two primaries")
    with sql.connect(server, timeout_s=36_000) as session:
        states = {row["name"]: row["state"] for row in session.rows(STATES) if row["name"] in lab.GROUP_DATABASES}
        if not states:
            raise LabError(f"{server} has no database of the group")
        copies = {row["name"]: bool(row["ready"]) for row in session.rows(READY)}
        if not accept_loss:
            if behind := [name for name, ready in copies.items() if not ready]:
                raise LabError(f"{server} was not synchronized, so confirmed work is missing in: {', '.join(behind)}")
            if not copies and servers.works_alone() != server:
                raise LabError(f"The group is gone on {server}, so nobody can say whether confirmed work is missing")
        shell.on_server(server, f"touch {servers.ALONE} && {CLUSTER_OFF}")
        if copies:  # none: this is the second attempt
            # ALTER DATABASE ... SET HADR OFF does nothing here, and says so only in a message. This works.
            session.run(f"DROP AVAILABILITY GROUP {lab.GROUP}")
        for name in [name for name, state in states.items() if name in copies or state == "RESTORING"]:
            # Without the second word SQL Server throws the publication for the website away, unless it was made here.
            session.run(f"RESTORE DATABASE [{name}] WITH RECOVERY, KEEP_REPLICATION")
    take_address(server)
    return sorted(states)


def _answers(server: str) -> bool:
    try:
        with sql.connect(server, login_timeout_s=2, timeout_s=5):
            return True
    except sql.SqlError:
        return False


def take_address(server: str) -> None:
    """Moves the address that the applications know, by hand. arping tells the network's switches about it."""
    address = f"{lab.LISTENER.address}/24 dev eth0"
    has_it = f"ip address show to {lab.LISTENER.address} | grep -q ."
    shell.on_server(
        server, f"{has_it} || {{ ip address add {address} && arping -q -c 2 -A -I eth0 {lab.LISTENER.address}; }}"
    )


def expect_alone(server: str, names: Sequence[str]) -> None:
    """Fails unless people work on this server, on no other, and in no group with the others.

    One database that is in the group already does not matter. Then this is the second attempt.
    """
    here = _open_for_work(server)
    if not set(names) <= here.keys() or all(here[name] for name in names):
        raise LabError(f"Nothing was done: {server} does not work alone, and the others would lose what they have")
    answering = [replica.name for replica in lab.REPLICAS if replica.name != server and _answers(replica.name)]
    if busy := [name for name in answering if _open_for_work(name).keys() & set(names)]:
        raise LabError(f"Nothing was done: people can work on {' and '.join(busy)} too, and that would be lost")


def _open_for_work(server: str) -> dict[str, bool]:
    """The databases that people can write to on this server, and whether they belong to the group."""
    with sql.connect(server) as session:
        return {row["name"]: bool(row["in_the_group"]) for row in session.rows(OPEN_FOR_WORK)}


def three_again(server: str, names: Sequence[str]) -> None:
    """Builds the group anew around the server that has the data. It goes on working meanwhile.

    The others are started with their cluster switched off. What they have is older, and nobody needs it any more.
    """
    # After a power cut it is off too, and an address that was moved by hand is gone.
    store.start()
    servers.start([server])
    expect_alone(server, names)
    others = [replica for replica in lab.REPLICAS if replica.name != server]
    servers.start([other.name for other in others], without_cluster=True)
    # If only the group was lost the cluster still runs, and would try to promote a server that is being emptied.
    databases.everywhere(lambda name: shell.on_server(name, CLUSTER_OFF), lab.REPLICAS)
    take_address(server)

    def forget(other: str) -> None:
        with sql.connect(other, timeout_s=600) as session:
            if session.value("SELECT COUNT(*) FROM sys.availability_groups"):
                session.run(f"DROP AVAILABILITY GROUP {lab.GROUP}")
        for name in names:
            databases.drop(other, name)

    databases.everywhere(forget, others)
    for replica in lab.REPLICAS:
        # The cluster starts from nothing, like on the first day. Its old plan is about a group that is gone.
        shell.on_server(replica.name, f"systemctl unmask {CLUSTER}; rm -f /var/lib/pacemaker/cib/cib* {servers.ALONE}")
    install.run(limit="replicas", cluster_group_starts_on=server)
    fill_the_group(names)


def fill_the_group(names: Sequence[str]) -> None:
    """Gives databases that only the primary has to the other replicas. People work with them meanwhile."""
    for name in names:
        with sql.connect(lab.LISTENER.name, databases.TOOLBOX, timeout_s=3600) as session:
            session.run("EXEC bak.BackupDatabases @Type = 'FULL', @DatabaseName = %s, @StartChain = 1", (name,))
    # A commit waits for one more replica, and until the first one has been filled there is none. For 0.6 GB that would
    # be 17 seconds in which nobody can work, and for 100 GB an hour. The cluster would set it back to 1 half a minute
    # after it takes over again. It is done here, so that it is done when this returns.
    with cluster.looking_away():
        group.need_secondaries(0)
        for name in names:
            if not group.has(name):
                group.add(name)
        group.wait_until_synchronized(names)
        group.need_secondaries(1)


def replace(server: str, tell: Callable[[str], object]) -> None:
    """A new server in the place of one that is lost or cannot be trusted any more. People go on working meanwhile."""
    packages.fetch_missing()  # before the old one is gone
    if server == lab.RECOVERY.name:
        _replace_the_recovery_server(tell)
    else:
        _replace_a_replica(server, tell)


def _replace_a_replica(server: str, tell: Callable[[str], object]) -> None:
    primary = group.primary()
    if server == primary:
        raise LabError(f"{server} is the primary. Move that to another server first: opslab move")
    if _answers(server):
        # It is replaced because nobody trusts it any more. If this does not work either, sales stop for ten seconds.
        with contextlib.suppress(sql.SqlError):
            group.suspend(server)
    servers.destroy([server])
    # It may have been lost in the middle of a copy. Then the primary would wait for that, and the new one for ever.
    group.forget_copies(server)
    servers.start([server])
    tell("a new server has the name and the address, and nothing else")
    install.run(limit="replicas")
    databases.deploy_toolbox(server)
    tell("SQL Server is installed, and the server has joined the group")
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=36_000)
    cluster.wait_until_it_counts_on(server)
    tell(f"{server} has everything and could take over")
    replication.deploy()


def _replace_the_recovery_server(tell: Callable[[str], object]) -> None:
    server = lab.RECOVERY.name
    servers.destroy([server])
    servers.start([server])
    tell("a new server has the name and the address, and nothing else")
    install.run(limit=server)
    databases.deploy_toolbox(server)
    tell("SQL Server and Integration Services are installed, and the jobs run")
    connect_the_others(tell)
    backups.roll_delayed_copies()
    tell("the delayed copies are back")


def from_the_store(tell: Callable[[str], object]) -> dict[str, dt.datetime]:
    """Makes three new servers in place of the old ones and brings the group's databases back on the first of them.

    All it needs is the store, secrets/ and this repository. Returns the moment that each database has reached. From
    then on people can work, and fill_the_group gives the other two their copies.
    """
    # What is still on the old servers is thrown away below. This is the last moment to find out that nobody has the
    # passwords, or that the store is empty.
    vault.load()
    store.start()
    saved = catalog.with_full_backup()
    if missing := [name for name in lab.GROUP_DATABASES if name not in saved]:
        raise LabError(f"Nothing was done: the store has no full backup of {' or '.join(missing)}")
    packages.fetch_missing()
    replicas = [replica.name for replica in lab.REPLICAS]
    # If the recovery server is gone too, nobody knows which build made the backups. The newest one is never too old.
    build = install.build_in_use(otherwise=install.BUILDS[-1])
    servers.destroy(replicas)
    servers.start(replicas)
    tell("three new servers have an address and nothing else")
    install.run(limit="replicas", engine_build=build)
    databases.everywhere(databases.deploy_toolbox, lab.REPLICAS)
    tell("SQL Server and the cluster are installed, and the group is empty")
    with sql.connect(lab.LISTENER.name, databases.TOOLBOX, timeout_s=36_000) as session:
        session.run("EXEC bak.SyncCatalog @Files = %s", (json.dumps(catalog.read()),))
        reached = {
            name: session.value("EXEC bak.RestoreLost @DatabaseName = %s", (name,)) for name in lab.GROUP_DATABASES
        }
    tell("the databases are back: " + ", ".join(f"{name} as it was at {at:%H:%M:%S}" for name, at in reached.items()))
    return reached


def connect_the_others(tell: Callable[[str], object]) -> None:
    """Fills the website's database and the warehouse from the beginning, while people work.

    Either they are new, or they remember a history that ended with the old servers.
    """
    if not _answers(lab.RECOVERY.name):
        raise LabError(
            f"People can work again. But {lab.RECOVERY.name} does not answer, and it has the website's copy, the "
            f"warehouse and the delayed copies. Start it, or build a new one: opslab replace {lab.RECOVERY.name}"
        )
    replication.start_over()
    replication.wait_until_equal()
    tell("the website's copy of the orders is up to date")
    warehouse.deploy()
    warehouse.load_and_compare()
    warehouse.run_every_five_minutes(on=True)
    tell("the warehouse has read everything and agrees with the trade system")
