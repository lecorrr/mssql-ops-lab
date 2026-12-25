"""What only the cluster may do. Whoever moves the primary with T-SQL is overruled by Pacemaker a moment later."""

import time

from opslab import group, lab, shell, sql
from opslab.errors import LabError

RESOURCE = "ag_cluster-clone"
# A move takes about 25 seconds. As long as the order stands, the cluster goes on trying, with nobody as the primary.
MOVE_TIMEOUT_S = 90


def move_primary(to: str) -> float:
    """An orderly failover. Returns after how many seconds the new primary answered at the listener's address."""
    lab.machine(to)
    write_everything_down(group.primary())
    began = time.monotonic()
    shell.on_server(to, f"pcs resource move {RESOURCE} {to} --master")
    try:
        wait_for_primary(to, timeout_s=MOVE_TIMEOUT_S)
    finally:
        # The move is a rule that says "it belongs there". Left behind, it would pull the primary back every time.
        shell.on_server(to, f"pcs resource clear {RESOURCE}")
    return time.monotonic() - began


def write_everything_down(server: str) -> None:
    """A checkpoint in every database of the group, right before the server stops being the primary.

    As a secondary it begins with what it had not written to its data files yet, and then takes all of that back page by
    page from the new primary. That was 123 MB of log and three minutes with one replica less. Now it is a few seconds.
    """
    with sql.connect(server, timeout_s=600) as session:
        for database in {state.database for state in group.states(server) if state.database}:
            session.run(f"USE [{database}]; CHECKPOINT; USE master")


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
