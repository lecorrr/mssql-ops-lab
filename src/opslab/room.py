"""Whether this computer has room for the lab. It is asked before anything starts.

SQL Server takes the memory it is allowed and keeps it. A desktop that runs out does not slow down, it freezes.
"""

import ipaddress
import json
import math
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from opslab import lab, shell
from opslab.errors import LabError

GIB = 1024**3
# Has to stay free for the desktop itself. A pipeline has none that could freeze.
SPARE = (1 if os.environ.get("CI") else 2) * GIB
DOCKER_MAJOR = 28
# For a lab that has its files already. Its logs and backups go on growing.
GOES_ON_GIB = 2


@dataclass(frozen=True)
class Process:
    name: str
    bytes: int


def available_memory(meminfo: str | None = None) -> int:
    """What programs can still take without swapping, as Linux itself estimates it."""
    text = meminfo if meminfo is not None else Path("/proc/meminfo").read_text(encoding="ascii")
    found = re.search(r"^MemAvailable:\s+(\d+) kB$", text, re.MULTILINE)
    if not found:
        raise LabError("/proc/meminfo has no MemAvailable. The lab runs on Linux only")
    return int(found[1]) * 1024


def shortage(available: int, needed: int) -> str | None:
    """Says what is missing, or None if there is room. Swap does not count: a desktop that lives on it has frozen."""
    if available >= needed + SPARE:
        return None
    return (
        f"The lab may take up to {needed / GIB:.1f} GiB, {SPARE / GIB:.0f} GiB more have to stay free for everything "
        f"else, and there are {math.floor(available / GIB * 10) / 10} GiB. "
        f"Close something that uses {math.ceil((needed + SPARE - available) / GIB * 10) / 10} GiB."
    )


def computer() -> str:
    """For the measurements. Numbers mean something only together with the computer that they come from."""
    memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB
    return f"{os.cpu_count()} threads, {memory:.0f} GiB of memory"


def biggest_processes(count: int = 8) -> list[Process]:
    lines = shell.run(["ps", "-eo", "rss=,comm=", "--sort=-rss"]).splitlines()[:count]
    return [Process(line.split(None, 1)[1], int(line.split(None, 1)[0]) * 1024) for line in lines]


def limits() -> dict[str, int]:
    """The memory limit of each service, from compose.yaml itself."""
    services = json.loads(shell.compose("config", "--format", "json"))["services"]
    without = [name for name, service in services.items() if "mem_limit" not in service]
    if without:
        raise LabError(f"compose.yaml gives no memory limit to: {', '.join(without)}")
    return {name: int(service["mem_limit"]) for name, service in services.items()}


def running() -> set[str]:
    return set(shell.compose("ps", "--services", "--status", "running").split())


def check_docker() -> None:
    """The servers have no published ports: this computer reaches them by their addresses."""
    version, system, security = shell.run(
        ["docker", "info", "--format", "{{.ServerVersion}}|{{.OperatingSystem}}|{{.SecurityOptions}}"]
    ).split("|")
    if int(version.split(".")[0]) < DOCKER_MAJOR:
        raise LabError(
            f"Docker {version} is too old. The servers run systemd without being privileged containers, "
            f"and that takes Docker {DOCKER_MAJOR} or newer."
        )
    if "Docker Desktop" in system or "name=rootless" in security:
        raise LabError(
            "This Docker keeps its networks in a virtual machine or a namespace of its own, so the servers cannot be "
            "reached from here. The lab needs the ordinary Docker Engine on Linux."
        )


def networks_in_use(route_table: str) -> dict[ipaddress.IPv4Network, str]:
    """The networks this computer is in, by their interface. Reads /proc/net/route, where addresses are hexadecimal."""
    found = {}
    for line in route_table.splitlines()[1:]:
        interface, target, _, _, _, _, _, mask, *_ = line.split()
        address, netmask = (int.from_bytes(bytes.fromhex(value), "little") for value in (target, mask))
        if netmask:
            found[ipaddress.IPv4Network((address, netmask.bit_count()))] = interface
    return found


def check_network(route_table: str, own: str) -> None:
    """The lab's addresses must not belong to a network this computer is already in, such as a VPN."""
    wanted = ipaddress.IPv4Network(f"{own}.0/24")
    for taken, interface in networks_in_use(route_table).items():
        if interface != lab.BRIDGE and taken.overlaps(wanted):
            raise LabError(
                f"{wanted} is already in use here: {taken} on {interface}. "
                "Choose another one with a line in .env: LAB_NET=10.78.0"
            )


def check_disk(needed_gib: float, path: Path) -> None:
    free = shutil.disk_usage(path).free / GIB
    if free < needed_gib:
        raise LabError(f"This needs {needed_gib:.0f} GiB of disk, and {path} has {free:.0f} GiB free.")


def docker_folder() -> Path:
    """Where the images and volumes are. Without the right to look there, the root of the disk has to do."""
    folder = Path(shell.run(["docker", "info", "--format", "{{.DockerRootDir}}"]).strip())
    return folder if folder.exists() else lab.ROOT


def check(needed_gib: float) -> int:
    """Raises if there is no room. Returns the memory that everything that is not running yet may take."""
    check_docker()
    if not running():
        check_network(Path("/proc/net/route").read_text(encoding="ascii"), lab.network())
        check_disk(needed_gib, docker_folder())
    up = running()
    needed = sum(limit for name, limit in limits().items() if name not in up)
    problem = shortage(available_memory(), needed)
    if problem:
        users = "\n".join(f"  {process.bytes / GIB:5.1f} GiB  {process.name}" for process in biggest_processes())
        raise LabError(f"{problem}\nThe biggest programs now:\n{users}")
    return needed
