"""What every drill needs: people who work meanwhile, and a check that the lab is as it was before."""

import random
import time
from collections.abc import Iterator
from contextlib import contextmanager

from opslab import cashiers, group, lab
from opslab.errors import LabError
from opslab.story import LOST, PAUSE, SOLD, Story

# Shorter pauses are not worth a word. Without any trouble the longest one is about 0.1 s.
PAUSE_S = 1.0
# From here on people would call it an outage.
OUTAGE_S = 5.0
# The cluster checks each server this often, and a failover has to wait for a check that has just begun. Each run begins
# somewhere else between two checks. If all began at the same moment, five runs would be one run, measured five times.
BETWEEN_TWO_CHECKS_S = 11


@contextmanager
def sales(story: Story, *, per_second: float = 20, may_lose_s: float = 0, outages: int = 1) -> Iterator[None]:
    """Cashiers sell from before the incident until everything is well again.

    Every sale that was confirmed to one of them has to be there afterwards, or at most those of the last may_lose_s
    seconds before the clock was started. Each time in which nobody could sell counts, not only the first: a server
    that comes back can disturb the others once more, and that is one outage more than there should be.
    """
    crew = cashiers.Crew(per_second=per_second)
    crew.start()
    try:
        time.sleep(5 + random.uniform(0, BETWEEN_TWO_CHECKS_S))
        yield
        time.sleep(5)
    finally:
        report = crew.stop()
    lost = set(cashiers.missing(report.sales))
    pauses = report.pauses(longer_than_s=PAUSE_S)
    story.measure(SOLD, len(report.sales))
    story.measure(LOST, len(lost))
    story.measure(PAUSE, sum(length_s for _, length_s in pauses))
    for began, length_s in pauses:
        story.note(f"from {story.when(began):.1f} s on nobody could sell for {length_s:.1f} s")
    story.measure("confirmations that got lost with the connection, but not the sale", report.found_again)
    if report.refused:
        story.note(f"{report.refused} customers left because the shelf was empty. To fill it: opslab load --replace")
    times = [story.when(sale.confirmed_at) for sale in report.sales if sale.identity.hex() in lost]
    if times and (min(times) < -may_lose_s or max(times) > 0):
        raise LabError(
            f"{len(lost)} sales were confirmed and are gone. They are from {min(times):.0f} s to {max(times):.0f} s"
        )
    if times:
        story.measure("the oldest lost sale was this long before the disaster, s", -min(times))
    long = [f"{length_s:.0f} s from {story.when(began):.0f} s on" for began, length_s in pauses if length_s >= OUTAGE_S]
    if len(long) > outages:
        raise LabError(f"Nobody could sell {len(long)} times, and {outages} was expected: {', '.join(long)}")


def all_is_well(story: Story) -> None:
    """Back where the drill began: three full replicas, and every commit waits for a second one."""
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=300)
    if group.secondaries_needed() != 1:
        raise LabError("The primary confirms work that no other server has")
    after_s = story.tell("all three replicas have everything again")
    story.measure("until all three replicas had everything again, s", after_s)


def others(server: str) -> tuple[str, ...]:
    return tuple(replica.name for replica in lab.REPLICAS if replica.name != server)
