"""SQL Server counts time by itself, and after some starts it counts wrong without a word about it.

Every WAITFOR, every timeout and the times in the transaction log depend on that. What it looks like:
docs/postmortems/25-the-clock-that-ran-too-fast.md
"""

import time

from opslab import cluster, console, databases, lab, servers, shell, sql

TRIES = 3


def wrong() -> dict[str, float]:
    """The servers whose clock is more than 10 % wrong, and how many seconds they count in one."""
    speeds = databases.everywhere(_speed, lab.SERVERS)
    return {server: speed for server, speed in speeds.items() if not 0.9 < speed < 1.1}


def put_right() -> None:
    """Only a new start helps. That can go wrong again, and does so more often when several start together."""
    for _ in range(TRIES):
        found = wrong()
        if not found:
            return
        for server, speed in found.items():
            console.step(f"SQL Server on {server} counts {speed:.1f} seconds in one, so it starts once more")
            shell.compose("restart", server, timeout_s=300)
            servers.wait_for_boot(server)
            if server != lab.RECOVERY.name:
                cluster.wait_until_it_counts_on(server)  # Then the next one may go.
    console.warn(f"SQL Server started {TRIES} times more and may still count its seconds wrong. See: make verify")


def _speed(server: str) -> float:
    query = "SELECT ms_ticks AS ticks, SYSDATETIME() AS now FROM sys.dm_os_sys_info"
    with sql.connect(server) as session:
        first = session.rows(query)[0]
        time.sleep(1)
        last = session.rows(query)[0]
    return float((last["ticks"] - first["ticks"]) / 1000 / (last["now"] - first["now"]).total_seconds())
