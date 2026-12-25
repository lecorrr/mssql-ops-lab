"""Starting the servers, without any."""

import time

import pytest

from opslab import servers
from opslab.errors import LabError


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
