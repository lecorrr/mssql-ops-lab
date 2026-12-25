"""Another build of SQL Server on all four servers, one after the other, while people go on working.

The order is Microsoft's: whatever is not the primary first, then the primary moves to a server that is done, and the
old one is the last. An updated primary could no longer send its log to a server with an older version.
"""

from collections.abc import Callable

from opslab import backups, cluster, console, databases, group, install, lab, packages, shell
from opslab.errors import LabError

RESTART_DUE = "/var/opt/mssql/restart-due"


def is_due(server: str, build: str) -> bool:
    """Also if the configuration has changed and waits for a restart."""
    waits = shell.on_server(server, f"test -e {RESTART_DUE} && echo yes || true").strip()
    return waits == "yes" or install.build_of(server) != build


def roll(build: str, tell: Callable[[str], object] = console.step) -> None:
    """Changes only the servers that run another build, or that wait for a restart to take on a changed setting."""
    for replica in lab.REPLICAS:
        if stopped := group.resume(replica.name):
            names = " and ".join(stopped)
            tell(f"{replica.name} goes on with {names}, which had been suspended, as by an update that was interrupted")
    due = [server.name for server in lab.SERVERS if is_due(server.name, build)]
    if not due:
        tell(f"every server runs {packages.engine_builds()[build]} already, and none waits for a restart")
        return
    cluster.wait_until_idle(group.primary())
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=60)
    for database in lab.GROUP_DATABASES:
        backups.back_up("FULL", database)
    tell("both databases have a fresh backup")

    if lab.RECOVERY.name in due:
        install.run("patch.yml", limit=lab.RECOVERY.name, engine_build=build)
        tell(f"{lab.RECOVERY.name} is done")
    old_primary = group.primary()
    for server in due:
        if server not in (lab.RECOVERY.name, old_primary):
            _one_replica(server, build)
            tell(f"{server} is done and has everything again")
    if old_primary in due:
        successor = cluster.successor()
        cluster.move_primary(successor)
        tell(f"{successor} is the primary now")
        group.wait_until_synchronized(lab.GROUP_DATABASES)
        _one_replica(old_primary, build)
        tell(f"{old_primary} is done, and it was the last one")
    databases.everywhere(lambda name: _expect(name, build), lab.SERVERS)


def _one_replica(server: str, build: str) -> None:
    """The primary stops waiting for this server, and the cluster takes its hands off it. Then it can go away.

    It is back when both have it back. Until then nobody could take over if the primary failed.
    """
    group.suspend(server)
    shell.on_server(server, f"pcs node standby {server} --wait=120", timeout_s=150)
    try:
        install.run("patch.yml", limit=server, engine_build=build)
    finally:
        shell.on_server(server, f"pcs node unstandby {server}")
    group.resume(server)
    cluster.wait_until_idle(server)
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=600)


def _expect(server: str, build: str) -> None:
    if (found := install.build_of(server)) != build:
        raise LabError(f"It still runs {found}")
