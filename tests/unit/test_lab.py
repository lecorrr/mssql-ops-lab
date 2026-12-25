"""compose.yaml, Ansible's inventory and the package itself each know the machines. They have to agree."""

import re
from pathlib import Path

import pytest
import yaml

from opslab import lab, shell
from opslab.errors import LabError

COMPOSE = yaml.safe_load((lab.ROOT / "compose.yaml").read_text(encoding="utf-8"))
MACHINES = (*lab.SERVERS, lab.BIG, lab.STORE, lab.GRAFANA, lab.PROMETHEUS, lab.ALERTMANAGER, lab.MAILBOX)


def number_in(address: str) -> int:
    match = re.fullmatch(r"\$\{LAB_NET:-10\.77\.0\}\.(\d+)", address)
    assert match, f"{address} does not follow LAB_NET"
    return int(match[1])


def test_every_machine_has_the_same_address_in_compose() -> None:
    given = {
        name: number_in(service["networks"]["servers"]["ipv4_address"])
        for name, service in COMPOSE["services"].items()
        if isinstance(service["networks"], dict)
    }
    del given["sql-exporter"]  # only Prometheus talks to it, by its name
    assert given == {machine.name: machine.host_number for machine in MACHINES}


def test_the_names_that_the_servers_know() -> None:
    names = {name: number_in(address) for name, address in COMPOSE["services"]["sql1"]["extra_hosts"].items()}
    assert names == {machine.name: machine.host_number for machine in (*lab.SERVERS, lab.LISTENER, lab.STORE)}


def test_every_server_has_the_same_address_in_the_inventory() -> None:
    inventory = yaml.safe_load((lab.ANSIBLE / "inventory.yml").read_text(encoding="utf-8"))["all"]["children"]
    given = {
        group: {name: host["host_number"] for name, host in content["hosts"].items()}
        for group, content in inventory.items()
    }
    assert given == {
        "replicas": {machine.name: machine.host_number for machine in lab.REPLICAS},
        "recovery": {lab.RECOVERY.name: lab.RECOVERY.host_number},
        "measuring": {lab.BIG.name: lab.BIG.host_number},
    }


def test_every_service_has_a_memory_limit_and_none_starts_with_the_computer() -> None:
    """A desktop that runs out of memory freezes, and after a power cut nobody has asked for the lab."""
    for name, service in COMPOSE["services"].items():
        assert service["mem_limit"] == service["memswap_limit"], name
        assert service["restart"] in ("no", "on-failure"), name


def test_docker_makes_no_folder_here() -> None:
    """It made packages/ for the first server of a fresh clone, as root, and nothing could be downloaded into it."""
    mounts = [mount for service in COMPOSE["services"].values() for mount in service.get("volumes", [])]
    of_the_packages = [mount for mount in mounts if "packages" in str(mount)]
    assert len(of_the_packages) == len((*lab.SERVERS, lab.BIG))
    assert all(mount["bind"] == {"create_host_path": False} for mount in of_the_packages)


def test_no_port_is_published() -> None:
    assert [name for name, service in COMPOSE["services"].items() if "ports" in service] == []


def test_every_foreign_image_is_pinned() -> None:
    foreign = {name: service["image"] for name, service in COMPOSE["services"].items() if "build" not in service}
    assert foreign
    assert [name for name, image in foreign.items() if not re.search(r":[\w.-]+@sha256:[0-9a-f]{64}$", image)] == []


def test_the_image_that_is_built_here_is_not_looked_for_elsewhere() -> None:
    """Nobody owns its name on Docker Hub, so anybody could take it, and would then run in every server."""
    own = {name: service.get("pull_policy") for name, service in COMPOSE["services"].items() if "build" in service}
    assert own == {server.name: "never" for server in (*lab.SERVERS, lab.BIG)}


def test_the_network_follows_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NET", "10.78.3")
    assert lab.machine("sql2").address == "10.78.3.12"


def test_the_network_follows_the_file_that_compose_reads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("LAB_NET", raising=False)
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    assert lab.network() == "10.77.0"
    (tmp_path / ".env").write_text("# another network\nBIG_MEMORY_MB=9000\nLAB_NET = 10.79.0\n", encoding="utf-8")
    assert lab.network() == "10.79.0"


def test_the_environment_wins_over_the_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lab, "ROOT", tmp_path)
    monkeypatch.setenv("LAB_NET", "10.78.0")
    (tmp_path / ".env").write_text("LAB_NET=10.79.0\n", encoding="utf-8")
    assert lab.network() == "10.78.0"


@pytest.mark.parametrize("value", ["", "10.77", "10.77.0.0", "10.77.300", "10.77.0/24", "servers", "10.77.0\n"])
def test_a_network_that_is_none_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("LAB_NET", value)
    with pytest.raises(LabError, match="LAB_NET is"):
        lab.network()


def test_an_unknown_machine_is_refused() -> None:
    with pytest.raises(LabError, match="There is no machine called 'sql9'"):
        lab.machine("sql9")


def test_a_program_that_fails_raises_with_what_it_said() -> None:
    with pytest.raises(shell.CommandError, match="Exit code 3") as failure:
        shell.run(["sh", "-c", "echo out; echo reason >&2; exit 3"])
    assert failure.value.output == "out\nreason"


def test_a_program_that_hangs_is_given_up() -> None:
    with pytest.raises(LabError, match=r"No answer within 0 s from: sleep 5"):
        shell.run(["sleep", "5"], timeout_s=0.1)


def test_a_program_that_is_missing_is_named() -> None:
    with pytest.raises(LabError, match="'no-such-program' is not installed"):
        shell.run(["no-such-program"])
