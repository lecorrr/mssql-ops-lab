"""Servers that are gone, in all the ways in which a server can be gone."""

import time

from opslab import (
    backups,
    cluster,
    group,
    install,
    lab,
    monitoring,
    packages,
    patch,
    rebuild,
    replication,
    servers,
    shell,
    sql,
    store,
    warehouse,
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
        group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=60, replicas=others(victim))
        replication.wait_until_equal()
        story.tell(f"what changes now shows on the website, although {victim} is still away")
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


def two_down(story: Story) -> None:
    """Two of the three servers lose their power, and the last one may not decide anything alone"""
    first = group.primary()
    second, last = others(first)
    with sales(story):
        shell.compose("kill", first, second)
        story.restart_clock(f"{first}, the primary, and {second} have no power")
        time.sleep(20)
        if _somebody_sells():
            raise LabError(f"{last} became the primary without a majority")
        story.tell(f"{last} is alone. It has no majority and does nothing by itself, as it should")

        names = rebuild.go_on_alone(last)
        cluster.wait_for_primary(last, timeout_s=30)
        after_s = story.tell(f"{last} works alone")
        story.measure("until the last server worked alone, with 20 s for the person who decides, s", after_s)

        story.tell(f"{first} and {second} get power again, and their cluster is kept off")
        rebuild.three_again(last, names)
        all_is_well(story)


def blackout(story: Story) -> None:
    """All servers and the store lose their power at the same moment, and get it back"""
    names = [server.name for server in lab.SERVERS]
    with sales(story):
        shell.compose("kill", lab.STORE.name, *names)
        story.restart_clock("nothing has power any more")
        store.start()
        shell.compose("start", *names)  # The power comes back for all of them at once.
        servers.start(names)
        story.tell("the power is back, and SQL Server answers everywhere")
        new = cluster.wait_for_primary(timeout_s=300)
        story.measure("until there was a primary, s", story.tell(f"{new} is the primary"))
        all_is_well(story)


def group_dropped(story: Story) -> None:
    """Somebody drops the availability group on the primary, and the cluster finds nobody who may take over"""
    server = group.primary()
    with sales(story):
        with sql.connect(server) as session:
            session.run(f"DROP AVAILABILITY GROUP {lab.GROUP}")
        story.restart_clock(f"the availability group is dropped on {server}, the primary")
        # While it goes, SQL Server marks the copies on the others as not synchronized. The cluster asks both, in vain.
        time.sleep(30)
        if _somebody_sells():
            raise LabError("The cluster has helped itself, and docs/runbooks/no-primary.md says that it cannot")
        story.tell(f"nobody took over. {server} has everything, and nobody gets there")
        rebuild.three_again(server, lab.GROUP_DATABASES)
        all_is_well(story)


def all_lost(story: Story) -> None:
    """The room with the three servers burns down. What is left is the store, the recovery server and this repository"""
    names = [replica.name for replica in lab.REPLICAS]
    with sales(story, may_lose_s=60):
        backups.back_up("LOG", "trade")
        time.sleep(20)
        shell.compose("kill", *names)
        story.restart_clock("the three servers are gone, about 20 s after the last log backup")
        rebuild.from_the_store(story.tell)
        story.measure("until people could work again, s", story.tell("people can work"))
        rebuild.fill_the_group(lab.GROUP_DATABASES)
        all_is_well(story)
    rebuild.connect_the_others(story.tell)


def new_server(story: Story) -> None:
    """A secondary is lost with its disk, and a new server takes its place while people work"""
    lost = cluster.successor()
    with sales(story):
        shell.compose("kill", lost)
        story.restart_clock(f"{lost}, a secondary, is gone with its disk")
        rebuild.replace(lost, story.tell)
        story.measure("until the new server had everything, s", story.tell("the group is complete"))
        all_is_well(story)


def recovery_lost(story: Story) -> None:
    """The recovery server is lost with the delayed copies, the warehouse and the website's database"""
    lost = lab.RECOVERY.name
    # A lab that is younger than the delay has none yet.
    had_copies = not backups.delayed_copies_missing()
    with sales(story, outages=0):
        shell.compose("kill", lost)
        story.restart_clock(f"{lost} is gone with its disk")
        rebuild.replace(lost, story.tell)
        story.measure("until it did all its work again, s", story.tell(f"{lost} does its work again"))
    warehouse.load_and_compare()
    if had_copies and (missing := backups.delayed_copies_missing()):
        raise LabError(f"There is no delayed copy of {' and '.join(missing)}")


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


def rolling_update(story: Story) -> None:
    """Another build of SQL Server on all four servers during working hours, and the way back to the first one"""
    first = install.build_of(group.primary())
    other = next(build for build in install.BUILDS if build != first)
    versions = packages.engine_builds()
    # The primary moves once on the way there and once on the way back.
    with sales(story, outages=2):
        story.restart_clock(f"the update to {versions[other]} begins")
        patch.roll(other, story.tell)
        done_s = story.tell("all four servers have the other build")
        story.measure("until all four servers had the other build, s", done_s)
        patch.roll(first, story.tell)
        story.measure(
            "until all of them were back, s", story.tell(f"all four servers run {versions[first]} again") - done_s
        )
        all_is_well(story)
