"""Starting the servers, without any."""

import contextlib
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from opslab import lab, servers, shell
from opslab.errors import LabError

WAITING_SCRIPT = lab.ROOT / "infra/ansible/roles/engine/files/wait-until-ready.sh"


def _is_still_waiting(folder: Path, *, log: str, process: int) -> bool:
    """Runs what systemd runs after it has started SQL Server, with this in its log and this process number."""
    journal = folder / "journalctl"
    journal.write_text(f"#!/bin/sh\necho '{log}'\n", encoding="utf-8")
    journal.chmod(0o755)
    surroundings = {"PATH": f"{folder}:{os.environ['PATH']}", "INVOCATION_ID": "1", "MAINPID": str(process)}
    try:
        subprocess.run(["bash", WAITING_SCRIPT], env=surroundings, check=True, timeout=1)
    except subprocess.TimeoutExpired:
        return True
    return False


@pytest.mark.parametrize(
    ("log", "waits"), [("Starting up database master.", True), ("Recovery is complete. No action is required.", False)]
)
def test_a_server_counts_as_started_when_it_has_opened_its_databases(tmp_path: Path, log: str, waits: bool) -> None:
    assert _is_still_waiting(tmp_path, log=log, process=os.getpid()) == waits


def test_nobody_waits_for_a_sql_server_that_has_died(tmp_path: Path) -> None:
    """systemd starts it again only when this script has ended. That was ten minutes later."""
    gone = subprocess.Popen(["true"])
    gone.wait()
    assert not _is_still_waiting(tmp_path, log="Starting up database master.", process=gone.pid)


@pytest.mark.parametrize(
    ("failed", "is_ready"),
    [
        ([lab.CATALOG_SERVICE], True),
        ([lab.CATALOG_SERVICE, lab.WAREHOUSE_SERVICE], True),
        (["pacemaker.service"], False),
    ],
)
def test_what_a_timer_starts_again_does_not_stop_a_start(
    failed: list[str], is_ready: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lab that was half built refused to go on: the list of backups was read before there was a database for it."""

    def on_server(_: str, script: str) -> str:
        return "degraded" if "is-system-running" in script else "\n".join(f"{unit} loaded failed" for unit in failed)

    monkeypatch.setattr(shell, "on_server", on_server)
    with contextlib.nullcontext() if is_ready else pytest.raises(LabError, match=f"not all of it works:\n{failed[0]}"):
        servers.wait_for_boot("sql4")


def test_all_services_that_a_timer_starts_are_known() -> None:
    timers = (lab.ROOT / "infra/ansible").rglob("*.timer")
    assert {f"{timer.stem}.service" for timer in timers} == {lab.CATALOG_SERVICE, lab.WAREHOUSE_SERVICE}


def test_the_start_waits_longer_than_the_servers_themselves() -> None:
    """Else it calls a server broken that is only still reading, as it did on a cold disk after 90 seconds."""
    script = WAITING_SCRIPT.read_text(encoding="utf-8")
    [times], [pause_s] = re.findall(r"seq (\d+)", script), re.findall(r"^    sleep ([\d.]+)$", script, re.MULTILINE)
    assert int(times) * float(pause_s) < servers.BOOT_TIMEOUT_S


def test_a_slow_start_says_what_it_waits_for(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def start_one(name: str) -> str:
        time.sleep(0.05)
        return f"key of {name}"

    monkeypatch.setattr(servers, "SLOW_AFTER_S", 0.01)
    monkeypatch.setattr(servers, "_start_one", start_one)
    assert servers._finish_starting(["sql1", "sql2"]) == {"sql1": "key of sql1", "sql2": "key of sql2"}
    assert capsys.readouterr().out.count("still starting") == 1


def test_a_server_that_does_not_come_up_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    def start_one(name: str) -> str:
        if name == "sql2":
            raise LabError("sql2 started, but not all of it works")
        return "key"

    monkeypatch.setattr(servers, "_start_one", start_one)
    with pytest.raises(LabError, match="sql2 started, but not all of it works"):
        servers._finish_starting(["sql1", "sql2"])


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    """What is asked of Docker to start a server. There is no packages/ yet, and nobody has built the image."""
    given: list[list[str]] = []

    def show(command: list[str]) -> None:
        given.append(command)
        assert "up" not in command or (tmp_path / "packages").is_dir(), "Docker refuses to start them without it"

    (tmp_path / "ssh").mkdir()
    monkeypatch.setattr(lab, "PACKAGES", tmp_path / "packages")
    monkeypatch.setattr(lab, "SECRETS", tmp_path)
    monkeypatch.setattr(servers, "works_alone", lambda: None)
    monkeypatch.setattr(servers, "_finish_starting", lambda names: dict.fromkeys(names, "key"))
    monkeypatch.setattr(shell, "compose", lambda *_: "the/image\n")
    monkeypatch.setattr(shell, "run", lambda _: "")
    monkeypatch.setattr(shell, "show", show)
    return given


def test_the_image_of_the_servers_is_built_once(monkeypatch: pytest.MonkeyPatch, commands: list[list[str]]) -> None:
    """Compose built it for each of them. The name belonged to the last one, and the servers came from another."""
    servers.start(["sql1", "sql2", "sql3", "sql4"])
    assert [command[2:] for command in commands if "build" in command] == [["build", "sql1"]]
    commands.clear()
    monkeypatch.setattr(shell, "run", lambda command: "1357434166ce\n" if command[-1] == "the/image" else "")
    servers.start(["sql1"])
    assert [command for command in commands if "build" in command] == []


def test_a_start_never_puts_a_new_server_in_the_place_of_an_old_one(commands: list[list[str]]) -> None:
    """SQL Server is in the container. Compose made a new one because the image had changed, and it was empty."""
    servers.start(["sql1"])
    assert "--no-recreate" in commands[-1]


def test_servers_that_were_switched_off_start_one_after_the_other(
    monkeypatch: pytest.MonkeyPatch, commands: list[list[str]]
) -> None:
    pauses: list[float] = []
    monkeypatch.setattr(shell, "compose", lambda *command: "sql1\nsql2\n" if "exited" in command else "the/image\n")
    monkeypatch.setattr(time, "sleep", pauses.append)
    servers.start(["sql1", "sql2", "sql3"])
    assert [command[-1] for command in commands if "up" in command] == ["sql1", "sql2", "sql3"]
    assert pauses == [servers.APART_S] * 2, "sql3 is new or runs already, and has no SQL Server to start"
