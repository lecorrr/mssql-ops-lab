"""The lab must not start on a computer that has no room for it."""

import ipaddress
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from opslab import lab, room, shell
from opslab.errors import LabError

MEMINFO = """\
MemTotal:       32105040 kB
MemFree:          912340 kB
MemAvailable:   15728640 kB
SwapFree:        8388604 kB
"""
# The numbers of two containers.
DATABASE, LOGS = "5" * 64, "6" * 64
# As in /proc/net/route: an address is written backwards. A default route, a network at home, a VPN and the lab's own.
ROUTES = (
    "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
    "enp5s0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
    "enp5s0\t0001A8C0\t00000000\t0001\t0\t0\t100\t00FFFFFF\t0\t0\t0\n"
    "wg0\t0000500A\t00000000\t0001\t0\t0\t0\t0000F8FF\t0\t0\t0\n"
    f"{lab.BRIDGE}\t004D0A0A\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n"
)


def test_only_memory_that_is_really_available_counts() -> None:
    assert room.available_memory(MEMINFO) == 15 * room.GIB


def test_without_that_line_nothing_is_guessed() -> None:
    with pytest.raises(LabError, match="has no MemAvailable"):
        room.available_memory("MemTotal: 1 kB\n")


def test_there_is_room_if_the_spare_memory_stays_free() -> None:
    needed = 12 * room.GIB
    assert room.shortage(needed + room.SPARE, needed) is None
    assert room.shortage(needed + room.SPARE - 1, needed) is not None


def test_the_answer_says_how_much_has_to_be_closed() -> None:
    problem = room.shortage(9 * room.GIB, 12 * room.GIB)
    assert problem is not None
    assert "there are 9.0 GiB" in problem
    assert f"uses {(3 * room.GIB + room.SPARE) / room.GIB:.1f} GiB" in problem


def test_whoever_closes_what_is_missing_has_room() -> None:
    """There were a few megabytes too little, and it said: close something that uses 0.0 GiB."""
    needed = 12 * room.GIB
    problem = room.shortage(needed + room.SPARE - 1, needed)
    assert problem is not None
    assert f"there are {(needed + room.SPARE) / room.GIB - 0.1:.1f} GiB" in problem
    assert "uses 0.1 GiB" in problem


def _start(folder: Path, name: str, control_group: str, own_mib: int, shared_mib: int) -> None:
    """A process, as Linux shows it in /proc."""
    process = folder / str(len(list(folder.iterdir())) + 1)
    process.mkdir()
    memory = f"RssAnon:\t{own_mib * 1024:8} kB\nRssFile:\t    1792 kB\nRssShmem:\t{shared_mib * 1024:8} kB\n"
    (process / "status").write_text(f"Name:\t{name}\nState:\tS (sleeping)\n{memory}", encoding="utf-8")
    (process / "cgroup").write_text(f"0::{control_group}\n", encoding="utf-8")


def test_what_is_stopped_together_is_one_line(tmp_path: Path) -> None:
    """Three lines were one browser and two were one database, and nothing said that it was another lab."""
    first, second, third, fourth, fifth = ("1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64)
    desktop = "/user.slice/user-1000.slice/user@1000.service"
    for shared_mib in (300, 900, 50):  # each shows the part of the shared memory that it has touched
        _start(tmp_path, "ora_m000", f"{desktop}/app.slice/oracle.service/libpod-payload-{first}", 40, shared_mib)
    _start(tmp_path, "conmon", f"{desktop}/app.slice/oracle.service/runtime", 1, 0)
    _start(tmp_path, "java", f"/system.slice/docker-{second}.scope", 500, 0)
    _start(tmp_path, "java", f"/system.slice/docker-{third}.scope/init.scope", 400, 0)
    _start(tmp_path, "java", f"{desktop}/user.slice/libpod-{fourth}.scope/container", 300, 0)
    _start(tmp_path, "sqlservr", f"/docker/{fifth}", 200, 0)
    for _ in range(2):
        _start(tmp_path, "brave", f"{desktop}/app.slice/app-brave.scope", 40, 20)
    (tmp_path / "90").mkdir()  # it has ended in the meantime
    (tmp_path / "kworker").mkdir()

    names = {first: "systemd-oracle", second: "shop", third: "shop", fourth: "log01"}
    found = room.biggest_users(room.processes(tmp_path), names, count=5)
    assert [(user.name, user.bytes / 2**20) for user in found] == [
        ("oracle.service (Podman)", 3 * 40 + 900),
        ("shop (Docker)", 900),
        ("log01 (Podman)", 300),
        (f"{fifth[:12]} (Docker)", 200),
        ("brave", 2 * 40 + 20),
    ]


def test_a_process_of_linux_itself_uses_nothing(tmp_path: Path) -> None:
    (tmp_path / "2").mkdir()
    (tmp_path / "2" / "status").write_text("Name:\tkthreadd\nState:\tS (sleeping)\n", encoding="utf-8")
    (tmp_path / "2" / "cgroup").write_text("0::/\n", encoding="utf-8")
    assert list(room.processes(tmp_path)) == []


def _refusal(monkeypatch: pytest.MonkeyPatch, containers: Mapping[str, str]) -> str:
    """What is said on a computer with a database in Docker, a log server in Podman and a browser."""

    def ask(command: Sequence[str]) -> str:
        if command[0] not in containers:
            raise LabError(f"'{command[0]}' is not installed")
        return containers[command[0]]

    everything = [
        room.Process("brave", "0::/user.slice", room.GIB, 0),
        room.Process("java", f"0::/user.slice/libpod-{LOGS}.scope/container", 2 * room.GIB, 0),
        room.Process("sqlservr", f"0::/docker/{DATABASE}", 3 * room.GIB, 0),
    ]
    monkeypatch.setattr(room, "check_docker", lambda: None)
    monkeypatch.setattr(room, "running", lambda: {"sql1"})
    monkeypatch.setattr(room, "limits", lambda: {"sql1": 8 * room.GIB, "sql2": 4 * room.GIB})
    monkeypatch.setattr(room, "available_memory", lambda: 4 * room.GIB)
    monkeypatch.setattr(room, "processes", lambda: everything)
    monkeypatch.setattr(shell, "run", ask)
    with pytest.raises(LabError, match=r"may take up to 4\.0 GiB") as refused:
        room.check(needed_gib=0)
    return str(refused.value)


def test_a_refusal_names_what_could_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    message = _refusal(monkeypatch, {"docker": f"{DATABASE} another-lab\n", "podman": f"{LOGS} log01\n"})
    assert message.endswith("now:\n    3.0 GiB  another-lab (Docker)\n    2.0 GiB  log01 (Podman)\n    1.0 GiB  brave")


def test_a_refusal_needs_no_podman(monkeypatch: pytest.MonkeyPatch) -> None:
    """The lab does not use it. When it is not there or does not answer, its containers keep their numbers."""
    assert f"2.0 GiB  {LOGS[:12]} (Podman)" in _refusal(monkeypatch, {"docker": f"{DATABASE} another-lab\n"})


def test_the_networks_of_this_computer() -> None:
    assert room.networks_in_use(ROUTES) == {
        ipaddress.IPv4Network("192.168.1.0/24"): "enp5s0",
        ipaddress.IPv4Network("10.80.0.0/13"): "wg0",
        ipaddress.IPv4Network("10.10.77.0/24"): lab.BRIDGE,
    }


@pytest.mark.parametrize("own", ["192.168.1", "10.80.0", "10.87.255"])
def test_a_network_that_is_taken_is_refused(own: str) -> None:
    with pytest.raises(LabError, match=r"is already in use here: .* Choose another one"):
        room.check_network(ROUTES, own)


@pytest.mark.parametrize("own", ["192.168.2", "10.88.0", "10.10.77"])
def test_a_free_network_and_the_labs_own_are_fine(own: str) -> None:
    room.check_network(ROUTES, own)


def test_too_little_disk_is_refused(tmp_path: Path) -> None:
    room.check_disk(0, tmp_path)
    with pytest.raises(LabError, match="This needs 1000000 GiB of disk"):
        room.check_disk(1_000_000, tmp_path)
