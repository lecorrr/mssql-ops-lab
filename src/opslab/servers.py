"""Starts the servers and makes them known to Ansible."""

import io
import tarfile
import time
from collections.abc import Iterable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait

from opslab import console, lab, shell
from opslab.errors import LabError

# After a power cut nothing is in the disk cache, and then SQL Server has needed a minute before it answered. systemd
# waits ten for it (wait-until-ready.sh), so whatever is wrong is known by then.
BOOT_TIMEOUT_S = 660
SLOW_AFTER_S = 45
# SQL Servers that start at the same moment take the processor away from each other. One in three has counted its
# seconds wrong after that (clocks.py).
APART_S = 3
# A note on the disk of a replica that was told to go on without the others.
ALONE = "/etc/opslab-works-alone"


def wait_for_boot(server: str) -> None:
    """'degraded' means that a unit failed, and a server should not be handed over like that. What a timer starts does
    not count. It gets its next chance without us, and there is an alert if it goes on failing. The list of the backups
    is read every minute, also in a lab that is half built and has no database for it.
    """
    deadline = time.monotonic() + BOOT_TIMEOUT_S
    state = "no answer"
    while time.monotonic() < deadline:
        # The command itself fails while the server is still starting, and says so on its output.
        state = shell.on_server(server, "systemctl is-system-running || true").strip()
        if state == "running":
            return
        if state == "degraded":
            failed = shell.on_server(server, "systemctl --failed --no-legend --plain || true").splitlines()
            if {line.split()[0] for line in failed} <= {lab.CATALOG_SERVICE, lab.WAREHOUSE_SERVICE}:
                return
            raise LabError(f"{server} started, but not all of it works:\n" + "\n".join(failed))
        time.sleep(0.5)
    raise LabError(f"{server} did not finish starting within {BOOT_TIMEOUT_S} s. It says: {state}")


def enroll(server: str) -> str:
    """Puts the lab's SSH key on a new server and returns the server's own key.

    Both go through Docker, so the first SSH connection already knows whom it talks to.
    """
    public = (lab.SECRETS / "ssh" / "id_ed25519.pub").read_text(encoding="ascii")
    shell.on_server(
        server,
        "install -m 0644 /dev/stdin /etc/ssh/authorized_keys/ansible",
        stdin=public,
    )
    host_key = shell.on_server(server, "cat /etc/ssh/ssh_host_ed25519_key.pub").split()
    return f"{lab.machine(server).address} {host_key[0]} {host_key[1]}"


def _start_one(server: str) -> str:
    wait_for_boot(server)
    return enroll(server)


def _finish_starting(names: list[str]) -> dict[str, str]:
    """Waits for all of them at the same time and returns their keys."""
    with ThreadPoolExecutor() as pool:
        starting = {name: pool.submit(_start_one, name) for name in names}
        if wait(starting.values(), timeout=SLOW_AFTER_S, return_when=FIRST_EXCEPTION).not_done:
            console.step("still starting: SQL Server reads 1.3 GB on each server first, and the disk takes its time")
        return {name: key.result() for name, key in starting.items()}


def _keep_cluster_off(names: list[str]) -> None:
    """Leaves a note in servers that are off, so that they start without their cluster.

    With real machines this is the network cable that stays unplugged until somebody has disabled the services.
    """
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as content:
        for unit in ("pacemaker.service", "corosync.service"):
            link = tarfile.TarInfo(unit)
            link.type, link.linkname = tarfile.SYMTYPE, "/dev/null"
            content.addfile(link)
    for name in names:
        container = shell.compose("ps", "--all", "--quiet", name).strip()
        shell.run(["docker", "cp", "-", f"{container}:/etc/systemd/system/"], stdin=archive.getvalue())


def works_alone() -> str | None:
    """The replica that goes on without the others, if there is one. This also finds it while it is switched off."""
    for replica in lab.REPLICAS:
        container = shell.compose("ps", "--all", "--quiet", replica.name).strip()
        if not container:
            continue
        try:
            shell.run(["docker", "cp", f"{container}:{ALONE}", "-"])
        except shell.CommandError as error:
            if "Could not find the file" not in error.output:
                raise
        else:
            return replica.name
    return None


def start(names: list[str], *, without_cluster: bool = False) -> None:
    if without_cluster:
        _keep_cluster_off(names)
    elif (alone := works_alone()) and {replica.name for replica in lab.REPLICAS} & set(names) - {alone}:
        raise LabError(
            f"{alone} works without the others. If they start now they are a majority, and there are two primaries, one"
            f" of them with old data. To have all three again: opslab recover three {alone}"
        )
    lab.PACKAGES.mkdir(exist_ok=True)  # They read it, and do not start without it.
    _build_their_image()
    # What Ansible has installed is in the container. If the image or compose.yaml has changed, Compose would put a new
    # one in its place: a server with the old name and nothing on it.
    switched_off = shell.compose("ps", "--services", "--status", "exited").split()
    for name in names:
        shell.show(["docker", "compose", "up", "--detach", "--wait", "--quiet-pull", "--no-recreate", name])
        if name in switched_off:
            time.sleep(APART_S)
    keys = _finish_starting(names)
    known = lab.SECRETS / "ssh" / "known_hosts"
    others = known.read_text(encoding="ascii").splitlines() if known.exists() else []
    addresses = {lab.machine(name).address for name in names}
    kept = [line for line in others if line.split(" ", 1)[0] not in addresses]
    known.write_text("\n".join([*kept, *keys.values()]) + "\n", encoding="ascii")


def _build_their_image() -> None:
    """Once. Compose builds it for each of them, and then the name belongs to the last one."""
    first = lab.REPLICAS[0].name
    image = shell.compose("config", "--images", first).strip()
    if not shell.run(["docker", "image", "ls", "--quiet", image]):
        shell.show(["docker", "compose", "build", first])


def exist() -> bool:
    return bool(shell.compose("ps", "--all", "--quiet", *(server.name for server in lab.SERVERS)).strip())


def expect_there() -> None:
    if not exist():
        raise LabError("There are no servers yet. Build the lab with: make up")


def expect_running() -> None:
    """One is enough. Without this a command blames the first thing that it misses, such as a file with passwords."""
    if not shell.compose("ps", "--quiet", "--status", "running", *(server.name for server in lab.SERVERS)).strip():
        expect_there()
        raise LabError("The servers are switched off. Start them with: make start")


def destroy(names: list[str]) -> None:
    """Throws servers away together with their disks. Those that are gone already are no problem."""
    containers = shell.compose("ps", "--all", "--quiet", *names).split()
    if not containers:
        return
    disks = '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}'
    volumes = shell.run(["docker", "inspect", "--format", disks, *containers]).split()
    shell.compose("rm", "--stop", "--force", *names)
    shell.run(["docker", "volume", "rm", *volumes])


def cut_off(server: str, others: Iterable[str]) -> None:
    """Drops everything between a server and some others, in both directions, like a broken switch between two rooms."""
    addresses = ", ".join(lab.machine(name).address for name in others)
    rules = f"""
table inet drill {{
  chain input {{ type filter hook input priority -10; policy accept; ip saddr {{ {addresses} }} drop; }}
  chain output {{ type filter hook output priority -10; policy accept; ip daddr {{ {addresses} }} drop; }}
}}
"""
    shell.on_server(server, "nft --file -", stdin=rules)


def reconnect(server: str) -> None:
    shell.on_server(server, "nft delete table inet drill")
