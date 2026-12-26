"""The containers themselves, which nothing in the monitoring watches."""

import re
import socket
import ssl
from collections import Counter

import pytest

from opslab import clocks, lab, room, shell

# Whoever has taken over a server can knock at all of these. One more is one more thing to think about.
REPLICA = {22, 1433, 1434, 5022, 9664}
DOORS = {
    **{replica.name: REPLICA for replica in lab.REPLICAS},
    lab.RECOVERY.name: {22, 1433, 1434},
    lab.STORE.name: {8333, 18333},
    "sql-exporter": {9399},
    "prometheus": {9090},
    "alertmanager": {9093},
    "mailpit": {1025, 8025},
    "grafana": {3000},
}


def _answers(command: str) -> dict[str, str]:
    """What each running container answers."""
    names = shell.compose("ps", "--services", "--status", "running").split()
    return {name: shell.compose("exec", "-T", name, "sh", "-c", f"{command} 2>/dev/null || true") for name in names}


def test_nobody_leaves_dead_processes_behind() -> None:
    """A dead process keeps its number until its parent has asked how it ended.

    The computer has 32,768 numbers, or a few million. The store's health check once used up one every two seconds.
    """
    dead: Counter[str] = Counter()
    for name, answer in _answers("cat /proc/[0-9]*/stat").items():
        processes = re.findall(r"^\d+ \((.*)\) (\S) ", answer, re.MULTILINE)
        assert processes, f"{name} shows no processes"
        dead.update(f"{process} in {name}" for process, state in processes if state == "Z")
    # One or two may be there for the moment between their end and the question.
    assert {what: times for what, times in dead.items() if times > 5} == {}


def test_the_lab_is_one_line_for_whoever_needs_its_memory() -> None:
    """The next lab that has no room says what to stop, and four servers with all their programs are one thing."""
    names = room.container_names("docker")
    users = {user.name: user.bytes for user in room.biggest_users(room.processes(), names, count=99)}
    assert users["mssql-ops-lab (Docker)"] > room.GIB
    assert "sqlservr" not in users


def test_every_open_port_is_one_that_we_know() -> None:
    """The store has more parts than the one that asks for a key. Behind the others anybody can delete the backups."""
    found = {}
    for name, answer in _answers("cat /proc/net/tcp /proc/net/tcp6").items():
        # The kernel writes addresses backwards: 0100007F is 127.0.0.1. State 0A is "listening".
        listening = re.findall(r"^\s*\d+: (\w+):(\w{4}) \w+:\w{4} 0A ", answer, re.MULTILINE)
        found[name] = {int(port, 16) for address, port in listening if not address.endswith(("7F", "01000000"))}
    assert found == DOORS


def test_the_second_door_of_the_store_opens_only_for_the_store() -> None:
    """New keys can be added through it. It wants to see the store's own certificate, and nobody else has that one."""
    context = ssl.create_default_context(cafile=lab.SECRETS / "pki" / "ca.crt")
    context.set_alpn_protocols(["h2"])
    with (
        socket.create_connection((lab.STORE.address, 18333), timeout=5) as line,
        context.wrap_socket(line, server_hostname=lab.STORE.address) as secret_line,
        pytest.raises(ssl.SSLError, match="certificate required"),
    ):
        secret_line.recv(1)


def test_every_server_counts_its_seconds_right() -> None:
    """If one does not, tests that wait or restore to a moment fail here and there, and only this one says why."""
    assert clocks.wrong() == {}
