"""What only the cluster may do. Whoever moves the primary with T-SQL is overruled by Pacemaker a moment later."""

import re
import shlex
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from opslab import group, lab, shell, sql
from opslab.errors import LabError

RESOURCE = "ag_cluster-clone"
READY_TIMEOUT_S = 120
# A move takes about 25 seconds. As long as the order stands, the cluster goes on trying, with nobody as the primary.
MOVE_TIMEOUT_S = 90


def move_primary(to: str) -> float:
    """An orderly failover. Returns after how many seconds the new primary answered at the listener's address."""
    lab.machine(to)
    wait_until_idle(to)
    wait_until_it_counts_on(to)
    # The cluster would obey also if this server lacks something: it stops the primary, and only then does SQL Server
    # refuse to take over. Right after a failover that is the rule, and once it was four minutes without sales.
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=READY_TIMEOUT_S, replicas=[to])
    write_everything_down(group.primary())
    began = time.monotonic()
    shell.on_server(to, f"pcs resource move {RESOURCE} {to} --master")
    try:
        wait_for_primary(to, timeout_s=MOVE_TIMEOUT_S)
    finally:
        # The move is a rule that says "it belongs there". Left behind, it would pull the primary back every time.
        shell.on_server(to, f"pcs resource clear {RESOURCE}")
    return time.monotonic() - began


def wait_until_idle(server: str, timeout_s: int = 120) -> None:
    """Waits until the cluster has nothing left to do. The server is only the one that is asked.

    When a server comes back, SQL Server there has everything again about ten seconds before the cluster has taken it
    back. A move that is asked for in that time gets mixed with the rest: the old primary stops at once, and then
    everybody waits until the cluster has started its part on the other server.
    """
    shell.on_server(server, f"crm_resource --wait --timeout={timeout_s}s", timeout_s=timeout_s + 30)


def wait_until_it_counts_on(server: str) -> None:
    """Waits until the cluster would make this server the primary.

    That SQL Server has everything there is not enough. The cluster gives no points to a server where its agent has not
    started the replica yet, and none for a while where something has failed.
    """
    began = time.monotonic()
    while time.monotonic() - began < READY_TIMEOUT_S:
        plan = shell.on_server(server, "crm_simulate --live-check --show-scores")
        if re.search(rf"promotion score on {server}: [1-9]", plan):
            return
        time.sleep(1)
    raise LabError(f"After {READY_TIMEOUT_S} s the cluster would still not make {server} the primary")


def write_everything_down(server: str) -> None:
    """A checkpoint in every database of the group, right before the server stops being the primary.

    As a secondary it begins with what it had not written to its data files yet, and then takes all of that back page by
    page from the new primary. That was 123 MB of log and three minutes with one replica less. Now it is a few seconds.
    """
    with sql.connect(server, timeout_s=600) as session:
        for database in {state.database for state in group.states(server) if state.database}:
            session.run(f"USE [{database}]; CHECKPOINT; USE master")


@contextmanager
def looking_away() -> Iterator[None]:
    """The cluster goes on watching nothing until the end of the block: it restarts nothing and moves nothing."""
    server = lab.REPLICAS[0].name
    # What it has begun it also finishes in this mode, and that can be taking a replica offline.
    wait_until_idle(server)
    shell.on_server(server, "pcs property set maintenance-mode=true")
    try:
        yield
        # It has to look at everything afresh before it takes over again. Three servers answer, and each answer has
        # the health check's five seconds in it.
        shell.on_server(server, "crm_resource --refresh --resource ag_cluster 2>/dev/null")
        time.sleep(10)
    finally:
        shell.on_server(server, "pcs property set maintenance-mode=false")


def change(*command: str) -> None:
    """Changes a setting of the group's resource without anybody noticing.

    Pacemaker restarts a resource whose settings change, and for the group that is an outage of more than a minute.
    """
    with looking_away():
        shell.on_server(lab.REPLICAS[0].name, shlex.join(command))


@dataclass(frozen=True)
class LeftBehind:
    maintenance: bool
    constraints: tuple[str, ...]
    standby: tuple[str, ...]


def left_behind() -> LeftBehind:
    """What a person may have forgotten: a cluster that only watches, a pinned primary, a server on leave."""
    ask = (
        "crm_attribute --name maintenance-mode --query --quiet --default false;"
        " cibadmin --query --scope constraints; cibadmin --query --scope nodes"
    )
    refused = ""
    for replica in lab.REPLICAS:
        try:
            answer = shell.on_server(replica.name, ask, timeout_s=20)
        except LabError as error:
            refused = str(error)
            continue
        pins = re.findall(r'id="(cli-[^"]+)"', answer)
        nodes = re.findall(r'<node [^>]*uname="([^"]+)"[^/]*?>(.*?)</node>', answer, re.DOTALL)
        away = [name for name, attributes in nodes if re.search(r'name="standby" value="(on|true)"', attributes)]
        return LeftBehind(answer.split(maxsplit=1)[0] == "true", tuple(dict.fromkeys(pins)), tuple(away))
    raise LabError(f"The cluster answers on no server: {refused}")


def wait_for_primary(*names: str, timeout_s: float = 180) -> str:
    """Waits until one of these servers, or any at all, answers at the listener's address. Returns its name."""
    began = time.monotonic()
    while time.monotonic() - began < timeout_s:
        try:
            with sql.connect(lab.LISTENER.name, login_timeout_s=2, timeout_s=5) as session:
                found = str(session.value("SELECT @@SERVERNAME"))
        except sql.SqlError:
            found = ""
        if found and (not names or found in names):
            return found
        time.sleep(0.3)
    raise LabError(f"After {timeout_s:.0f} s {' or '.join(names) or 'no server'} answers at the listener's address")


def successor() -> str:
    """A replica that could take over without losing anything."""
    old = group.primary()
    good = {state.replica for state in group.states() if state.is_good} - {old}
    if not good:
        raise LabError("No other replica has everything, so nobody could take over")
    return min(good)
