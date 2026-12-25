"""What the lab promises, and what is wrong with it. Asking changes nothing and breaks nothing."""

import time
from collections.abc import Callable, Iterator

from opslab import backups, clocks, databases, group, lab, monitoring, replication, sql, vault, warehouse
from opslab.errors import LabError


def check() -> Iterator[tuple[str, str]]:
    """Each promise with what is wrong. An empty text means that it is kept."""
    promises: list[tuple[str, Callable[[], str]]] = [
        ("the listener leads to the primary, and reports go to another replica", _listener),
        ("all three replicas have everything", _replicas),
        ("a commit waits for a second server", lambda: "" if group.secondaries_needed() == 1 else "it does not"),
        ("every backup in the store is young enough", _backups),
        ("no log backup is missing between them", _chains),
        ("the register totals agree with the movements", _totals),
        ("the website has what the service centre has", _website),
        ("the warehouse agrees with the trade system", _warehouse),
        ("no server's certificate runs out soon", lambda: ", ".join(vault.expiring())),
        ("no server's clock runs too fast or too slowly", _clocks),
        ("the monitoring sees every part and can send a mail", _monitoring),
        ("no alert is firing", _alerts),
    ]
    for text, ask in promises:
        try:
            yield text, ask()
        except LabError as error:
            yield text, str(error).splitlines()[0]


def _listener() -> str:
    with sql.connect(lab.LISTENER.name, "service", read_only=True) as session:
        reader = session.value("SELECT @@SERVERNAME")
    return "reports go to the primary" if reader == group.primary() else ""


def _replicas() -> str:
    good = {(state.replica, state.database) for state in group.states() if state.is_good}
    missing = [
        f"{name} on {replica.name}"
        for name in lab.GROUP_DATABASES
        for replica in lab.REPLICAS
        if (replica.name, name) not in good
    ]
    return ", ".join(missing)


def _backups() -> str:
    """Right after a start the log backups are as old as the pause was long. The job asks once a minute."""
    deadline = time.monotonic() + 90
    while (old := backups.too_old()) and time.monotonic() < deadline:
        time.sleep(5)
        backups.refresh_catalog()
    return ", ".join(old)


def _chains() -> str:
    backups.refresh_catalog()
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX, timeout_s=600) as session:
        session.run("EXEC bak.CheckChains")
    return ""


def _totals() -> str:
    with sql.connect(lab.LISTENER.name, databases.TOOLBOX, timeout_s=600) as session:
        session.run("EXEC onec.CheckTotals @DatabaseName = N'trade'")
    return ""


def _website() -> str:
    replication.wait_until_equal(120)
    return ""


def _warehouse() -> str:
    warehouse.load_and_compare()
    return ""


def _clocks() -> str:
    found = [f"{server} counts {speed:.1f} seconds in one" for server, speed in clocks.wrong().items()]
    return f"{', '.join(found)}, until: make start" if found else ""


def _monitoring() -> str:
    """Without this, "no alert is firing" would also be true if nobody watched, or if nobody could be told."""
    monitoring.mails()
    return ", ".join(monitoring.targets_down())


def _alerts() -> str:
    return ", ".join(dict.fromkeys(name for name, _, _ in monitoring.alerts_with_runbooks()))
