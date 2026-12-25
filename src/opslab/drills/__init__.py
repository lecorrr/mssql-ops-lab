"""Incidents on purpose. Each drill breaks something the way life does, repairs it as the runbook says, and measures.

A drill leaves the lab as it found it. It raises an error if something did not go as the runbook promises.
"""

from collections.abc import Callable

from opslab import clocks, console, group, lab, replication
from opslab.drills import data, outages
from opslab.errors import LabError
from opslab.story import Story, save

DRILLS: dict[str, Callable[[Story], None]] = {
    "planned-move": outages.planned_move,
    "power-cut": outages.power_cut,
    "hung-server": outages.hung_server,
    "cut-off": outages.cut_off,
    "two-down": outages.two_down,
    "blackout": outages.blackout,
    "group-dropped": outages.group_dropped,
    "all-lost": outages.all_lost,
    "new-server": outages.new_server,
    "recovery-lost": outages.recovery_lost,
    "rolling-update": outages.rolling_update,
    "bad-update": data.bad_update,
    "damaged-page": data.damaged_page,
}


def title(name: str) -> str:
    return (DRILLS[name].__doc__ or name).splitlines()[0]


def run(name: str, times: int = 1) -> list[Story]:
    """Saves the result only if every run went as the runbook promises."""
    if name not in DRILLS:
        raise LabError(f"There is no drill called '{name}'. There are: {', '.join(DRILLS)}")
    stories = []
    for number in range(1, times + 1):
        if times > 1:
            console.say(f"run {number} of {times}")
        story = Story(name, title(name))
        group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=60)
        DRILLS[name](story)
        clocks.put_right()
        group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=300)
        # Replication can look fine after a failover and still send nothing, so this sends something and waits for it.
        replication.wait_until_equal()
        story.tell("checked: what changes now shows on the website, and nothing is missing there")
        stories.append(story)
    save(stories)
    return stories
