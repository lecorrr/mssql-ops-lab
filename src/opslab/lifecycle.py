"""Switching the lab on and off, and removing it.

Memory is the reason that this is not just `docker compose`: SQL Server keeps what it was allowed until it stops, so
"off" has to mean that the memory is back, and "removed" that the disk is back too. Both are measured and said.
"""

import shutil
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from opslab import clocks, cluster, console, group, lab, monitoring, room, servers, shell, store, turn
from opslab.errors import LabError

# Everything that the lab keeps outside of Docker, apart from the environment that this program itself runs in.
LEFTOVERS = (
    lab.PACKAGES,
    lab.SECRETS,
    *(lab.ROOT / name for name in (".mypy_cache", ".pytest_cache", ".ruff_cache", ".ansible", ".mutants")),
)
ALL = ("--profile", "*")


@dataclass(frozen=True)
class Freed:
    memory: int
    disk: int


def start() -> None:
    """Starts what `stop` has stopped, and comes back when all three replicas have everything again."""
    room.check(room.GOES_ON_GIB)
    if not servers.exist():
        raise LabError("There are no servers yet. Build the lab with: make up")
    store.start()
    servers.start([server.name for server in lab.SERVERS])
    console.step(f"{cluster.wait_for_primary(timeout_s=300)} is the primary")
    clocks.put_right()
    # Before the copies are waited for. If one of them does not come, somebody will need the monitoring.
    monitoring.start()
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=600)
    console.step("all three replicas have everything")


def stop() -> Freed:
    """Stops everything. The disks stay as they are."""
    # Without it the next start can take minutes longer: docs/postmortems/06-the-slow-return.md
    with suppress(LabError):  # Nobody may be the primary, and it has to stop all the same.
        cluster.write_everything_down(group.primary())
    return _measure(lambda: shell.compose("stop", timeout_s=300))


def remove() -> Freed:
    """Deletes the containers, their disks and networks, the images, the packages and the secrets."""
    images = shell.compose(*ALL, "config", "--images").split()

    def everything() -> None:
        shell.compose(*ALL, "down", "--volumes", "--remove-orphans", "--timeout", "5", timeout_s=300)
        for image in dict.fromkeys(images):
            _remove_image(image)
        for path in LEFTOVERS:
            shutil.rmtree(path, ignore_errors=True)
        turn.NOTE.unlink(missing_ok=True)

    freed = _measure(everything)
    if left := [str(path.relative_to(lab.ROOT)) for path in LEFTOVERS if path.exists()]:
        raise LabError(f"All else is gone, but not {', '.join(left)}. Something in there belongs to another user")
    return freed


def _remove_image(image: str) -> None:
    try:
        shell.run(["docker", "image", "rm", image], timeout_s=300)
    except shell.CommandError as error:
        if "No such image" not in error.output:
            console.warn(f"{image} stays: {error.output.strip().splitlines()[-1]}")


def build_cache() -> str:
    """How much Docker keeps from building images. It belongs to all projects together, so nothing here deletes it."""
    lines = shell.run(["docker", "system", "df", "--format", "{{.Type}}|{{.Size}}"]).splitlines()
    return next(size for kind, size in (line.split("|") for line in lines) if kind == "Build Cache")


def _measure(work: Callable[[], object]) -> Freed:
    folder = room.docker_folder()

    def free() -> tuple[int, int]:
        return room.available_memory(), shutil.disk_usage(folder).free + shutil.disk_usage(
            lab.ROOT
        ).free * _is_elsewhere(folder)

    memory_before, disk_before = free()
    work()
    memory_after, disk_after = free()
    # If there was little to stop, other programs have taken more in the meantime.
    return Freed(max(memory_after - memory_before, 0), max(disk_after - disk_before, 0))


def _is_elsewhere(folder: Path) -> bool:
    """Whether Docker's folder and this repository are on two disks. Then both count."""
    return folder.stat().st_dev != lab.ROOT.stat().st_dev
