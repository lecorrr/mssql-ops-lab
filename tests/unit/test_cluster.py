"""What the cluster is asked, and in which order. Its answers come from the real one in tests/lab."""

import os
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from opslab import cluster, group, lab, shell
from opslab.errors import LabError

FILES = lab.ROOT / "infra/ansible/roles/cluster/files"
ONE = "resource ag_cluster is running on: sql1\nresource ag_cluster is running on: sql3 Promoted\n"
TWO = "resource ag_cluster is running on: sql2 Promoted\nresource ag_cluster is running on: sql3 Promoted\n"


@pytest.fixture
def done(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The orders that the cluster got, by their first three words, and whatever a test adds."""
    orders: list[str] = []

    def on_server(server: str, script: str, timeout_s: float = 60) -> str:
        assert server in {replica.name for replica in lab.REPLICAS}
        orders.append(" ".join(script.split()[:4]))
        return f"ag_cluster:0 promotion score on {server}: 10" if "--show-scores" in script else ""

    monkeypatch.setattr(shell, "on_server", on_server)
    monkeypatch.setattr("time.sleep", lambda seconds: orders.append(f"{seconds} s later"))
    return orders


def test_a_move_waits_until_the_cluster_has_nothing_else_to_do_and_the_server_has_everything(
    done: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise people wait for that as well. The first once made two moves ten seconds longer, and the second one was
    four minutes without sales.
    """
    monkeypatch.setattr(group, "primary", lambda: "sql1")
    monkeypatch.setattr(
        group,
        "wait_until_synchronized",
        lambda names, timeout_s, replicas: done.append(f"{' and '.join(replicas)} has {' and '.join(names)}"),
    )
    monkeypatch.setattr(cluster, "write_everything_down", lambda name: done.append(f"CHECKPOINT on {name}"))
    monkeypatch.setattr(cluster, "wait_for_primary", lambda name, timeout_s: done.append(f"{name} answers"))
    cluster.move_primary("sql2")
    assert done == [
        "crm_resource --wait --timeout=120s",
        "crm_simulate --live-check --show-scores",
        "sql2 has service and trade",
        "CHECKPOINT on sql1",
        "pcs resource move ag_cluster-clone",
        "sql2 answers",
        "pcs resource clear ag_cluster-clone",
    ]


def test_a_server_that_the_cluster_would_not_take_yet_is_waited_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new server had everything, and for two more minutes the cluster would not have made it the primary."""
    plans = [
        "ag_cluster:2 promotion score on none: 0\nag_cluster:0 promotion score on sql3: 20",
        "ag_cluster:2 promotion score on sql2: -INFINITY\nag_cluster:0 promotion score on sql3: 20",
        "ag_cluster:2 promotion score on sql2: 10\nag_cluster:0 promotion score on sql3: 20",
    ]
    monkeypatch.setattr(shell, "on_server", lambda *_: plans.pop(0))
    monkeypatch.setattr("time.sleep", lambda _: None)
    cluster.wait_until_it_counts_on("sql2")
    assert plans == []


def test_a_server_that_the_cluster_never_takes_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cluster, "READY_TIMEOUT_S", 0)
    with pytest.raises(LabError, match="the cluster would still not make sql2 the primary"):
        cluster.wait_until_it_counts_on("sql2")


def test_the_cluster_finishes_what_it_has_begun_before_it_looks_away(done: list[str]) -> None:
    """In maintenance mode it only begins nothing new. Once it still took a replica offline that was being filled."""
    with cluster.looking_away():
        done.append("the work")
    assert done == [
        "crm_resource --wait --timeout=120s",
        "pcs property set maintenance-mode=true",
        "the work",
        "crm_resource --refresh --resource ag_cluster",
        "10 s later",
        "pcs property set maintenance-mode=false",
    ]


def test_the_cluster_looks_again_even_if_the_work_fails(done: list[str]) -> None:
    with pytest.raises(ZeroDivisionError), cluster.looking_away():
        raise ZeroDivisionError
    assert done[-1] == "pcs property set maintenance-mode=false"


def _in_front_of(command: str, folder: Path, *arguments: str, **around: str) -> subprocess.CompletedProcess[str]:
    """Runs the script that stands in front of a command of the cluster. What it calls and reads is in the folder."""
    script = (FILES / f"{command}.sh").read_text(encoding="utf-8")
    here = re.sub(r"/(usr/sbin|opt/mssql-tools18/bin|var/opt/mssql/secrets)/", f"{folder}/", script)
    for name, content in {"script": here, **{name: f"#!/bin/bash\n{what}\n" for name, what in around.items()}}.items():
        (folder / name).write_text(content, encoding="utf-8")
        (folder / name).chmod(0o755)
    path = {"PATH": f"{folder}:{os.environ['PATH']}"}
    return subprocess.run([folder / "script", *arguments], env=path, capture_output=True, text=True, check=False)


def _ask(folder: Path, answers: Sequence[str], *question: str) -> tuple[int, str, int]:
    """What the agent asks. The cluster gives these answers one after the other, and then an error.

    Returns the exit code, the answer, and how often the cluster was asked.
    """
    for number, answer in enumerate(answers, 1):
        (folder / str(number)).write_text(answer, encoding="utf-8")
    cluster_itself = f'cd {folder}; echo "$@" >>asked; cat "$(wc --lines <asked)"'
    done = _in_front_of("crm_resource", folder, *question, crm_resource=cluster_itself, sleep="true")
    questions = (folder / "asked").read_text(encoding="utf-8").splitlines()
    assert set(questions) == {" ".join(question)}
    return done.returncode, done.stdout, len(questions)


@pytest.mark.parametrize(
    ("the_cluster_says", "the_agent_hears", "questions"),
    [
        ([ONE], ONE, 1),
        # In the second after a dead primary has come back.
        ([TWO, TWO, ONE], ONE, 3),
        # If it stays like that, it is so, and the agent has to do something.
        ([TWO] * 20, TWO, 20),
    ],
)
def test_the_agent_hears_of_two_primaries_only_if_they_stay(
    the_cluster_says: list[str], the_agent_hears: str, questions: int, tmp_path: Path
) -> None:
    """It takes itself for the wrong one of two, and that is an outage."""
    assert _ask(tmp_path, the_cluster_says, "-r", "ag_cluster", "--locate") == (0, the_agent_hears, questions)


def test_every_other_question_goes_straight_to_the_cluster(tmp_path: Path) -> None:
    """A move waits with the same command until the cluster has nothing to do, for up to two minutes."""
    assert _ask(tmp_path, [TWO], "--wait", "--timeout=120s") == (0, TWO, 1)


def test_an_error_of_the_cluster_stays_one(tmp_path: Path) -> None:
    assert _ask(tmp_path, [], "-r", "ag_cluster", "--locate") == (1, "", 1)


@pytest.mark.parametrize(
    ("the_agent_says", "sql_server_says", "the_cluster_hears"),
    [
        ("10", "echo '          0'", "10"),
        # With the same ten points as the others it can be the first that the cluster tries, and SQL Server refuses.
        ("10", "echo '          2'", "5"),
        # Without an answer nobody is taken for behind. The text of an error has numbers in it, too.
        ("10", "echo 'Error 18456'; exit 1", "10"),
        # The primary, and a server on which something has failed.
        ("20", "echo '          2'", "20"),
        ("-INFINITY", "echo '          2'", "-INFINITY"),
    ],
)
def test_a_server_that_is_behind_gets_fewer_points(
    the_agent_says: str, sql_server_says: str, the_cluster_hears: str, tmp_path: Path
) -> None:
    programs = {"crm_master": 'echo "$@"', "sqlcmd": sql_server_says, "passwd": ""}
    done = _in_front_of("crm_master", tmp_path, "-v", the_agent_says, "-l", "reboot", **programs)
    assert (done.returncode, done.stdout) == (0, f"-v {the_cluster_hears} -l reboot\n")
