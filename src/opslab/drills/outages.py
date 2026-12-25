"""Servers that are gone, in all the ways in which a server can be gone."""

from opslab import (
    cluster,
    group,
    monitoring,
    servers,
    shell,
    sql,
)
from opslab.drills.common import all_is_well, others, sales
from opslab.errors import LabError
from opslab.story import Story


def planned_move(story: Story) -> None:
    """Move the primary to another server while people work"""
    to = cluster.successor()
    with sales(story):
        story.restart_clock(f"the cluster is asked to make {to} the primary instead of {group.primary()}")
        cluster.move_primary(to)
        story.tell(f"{to} is the primary")
        all_is_well(story)


def power_cut(story: Story) -> None:
    """Pull the plug of the server that is the primary"""
    victim = group.primary()
    before = len(monitoring.mails())
    with sales(story):
        shell.compose("kill", victim)
        story.restart_clock(f"{victim}, the primary, has no power")
        new = cluster.wait_for_primary(*others(victim))
        story.measure("until a new primary answered, s", story.tell(f"{new} is the primary"))
        monitoring.wait_for("the mail", lambda: _arrived("ServerDown", before), timeout_s=150)
        story.measure("until the mail about it arrived, s", story.tell("the mail about it has arrived"))
        servers.start([victim])
        story.tell(f"{victim} has power again")
        all_is_well(story)


def _arrived(alert: str, mails_before: int) -> bool:
    mails = monitoring.mails()
    return any(alert in subject for subject in mails[: len(mails) - mails_before])


def hung_server(story: Story) -> None:
    """SQL Server on the primary hangs: the process is there, and answers nobody"""
    victim = group.primary()
    with sales(story):
        shell.on_server(victim, "pkill -STOP -x sqlservr")
        story.restart_clock(f"SQL Server on {victim}, the primary, hangs")
        # The cluster kills the process that hangs, and systemd starts a new one. But who has just hung does not get the
        # role back.
        new = cluster.wait_for_primary(*others(victim), timeout_s=240)
        story.measure("until a new primary answered, s", story.tell(f"{new} is the primary"))
        all_is_well(story)


def cut_off(story: Story) -> None:
    """The primary loses the network to the other two, but not to everybody"""
    victim = group.primary()
    rest = others(victim)
    with sales(story):
        servers.cut_off(victim, rest)
        story.restart_clock(f"{victim}, the primary, cannot reach {' and '.join(rest)} any more")
        try:
            answer = _try_to_write_at(victim)
            story.tell(f"a write made directly on {victim}: {answer}")
            new = cluster.wait_for_primary(*rest)
            story.measure("until a new primary answered, s", story.tell(f"{new} is the primary"))
            answer = _try_to_write_at(victim)
            story.tell(f"a write made directly on {victim}: {answer}")
        finally:
            servers.reconnect(victim)
        story.tell(f"{victim} has its network again")
        all_is_well(story)


def _somebody_sells() -> bool:
    try:
        cluster.wait_for_primary(timeout_s=2)
    except LabError:
        return False
    return True


def _try_to_write_at(server: str) -> str:
    """What somebody gets who does not use the listener. A cut-off primary must not promise what nobody else has."""
    try:
        with sql.connect(server, "service", login_timeout_s=3, timeout_s=8) as session:
            session.run("UPDATE web.Heartbeat SET BeatAt = SYSUTCDATETIME()")
    except sql.SqlError as error:
        return f"refused ({str(error)[:90]})"
    raise LabError(f"{server} is cut off from the others and still confirmed a write")
