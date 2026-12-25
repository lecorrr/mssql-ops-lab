"""What the cluster is asked, and in which order. Its answers come from the real one in tests/lab."""

import pytest

from opslab import cluster, group, lab, shell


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
