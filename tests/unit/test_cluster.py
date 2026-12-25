"""What the cluster is asked, and in which order. Its answers come from the real one in tests/lab."""

import pytest

from opslab import cluster, group, lab, shell
from opslab.errors import LabError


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
