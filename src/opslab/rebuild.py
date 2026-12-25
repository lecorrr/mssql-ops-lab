"""When the cluster cannot help itself: one server that goes on alone, or none at all, and the way back to three.

With two of three servers missing the cluster has no majority and decides nothing, which is right. Making the last one
the primary by hand with FORCE_FAILOVER_ALLOW_DATA_LOSS was tried here: the replica got the role, and its databases
never opened. They waited for something that needs the other two. So the databases leave the group instead.
"""

import contextlib
from collections.abc import Callable

from opslab import (
    backups,
    cluster,
    databases,
    group,
    install,
    lab,
    packages,
    replication,
    servers,
    sql,
    warehouse,
)
from opslab.errors import LabError


def _answers(server: str) -> bool:
    try:
        with sql.connect(server, login_timeout_s=2, timeout_s=5):
            return True
    except sql.SqlError:
        return False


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
