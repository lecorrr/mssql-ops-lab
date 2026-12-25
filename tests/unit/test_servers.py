"""Starting the servers, without any."""

import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from opslab import lab, servers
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
