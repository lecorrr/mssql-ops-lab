"""The lab must not start on a computer that has no room for it."""

import ipaddress
from pathlib import Path

import pytest

from opslab import lab, room
from opslab.errors import LabError

MEMINFO = """\
MemTotal:       32105040 kB
MemFree:          912340 kB
MemAvailable:   15728640 kB
SwapFree:        8388604 kB
"""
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
