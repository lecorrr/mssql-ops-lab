"""What the playbook has changed is read from what it says, because that is where a needless restart shows first."""

import os
import subprocess
import threading

import pytest
import yaml

from opslab import install, lab, packages, shell, sql

OUTPUT = """
TASK [engine : Configure the instance] *****************************************
ok: [sql1]
changed: [sql2]

TASK [engine : Give the instance its certificate and key] **********************
changed: [sql4] => (item=server.crt)
changed: [sql4] => (item=server.key)
skipping: [sql1]

RUNNING HANDLER [engine : Leave the restart to the rolling playbook] ***********
changed: [sql2]

PLAY RECAP *********************************************************************
sql1                       : ok=32   changed=0    unreachable=0    failed=0
sql2                       : ok=34   changed=2    unreachable=0    failed=0
"""


def test_every_change_is_named_once_with_its_server() -> None:
    assert install.changes(OUTPUT) == [
        "sql2: engine : Configure the instance",
        "sql4: engine : Give the instance its certificate and key",
        "sql2: engine : Leave the restart to the rolling playbook",
    ]


def test_a_run_without_changes_has_none() -> None:
    assert install.changes(OUTPUT.replace("changed: ", "ok: ")) == []


def test_ansible_is_found_no_matter_how_the_program_was_started() -> None:
    """A server had already been thrown away when the program found out that the shell does not know Ansible."""
    nowhere = {**os.environ, "PATH": "/nowhere"}
    subprocess.run([install.ANSIBLE, "--version"], env=nowhere, capture_output=True, check=True)


def test_what_is_missing_is_fetched_before_anything_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only `make up` had fetched the packages, and nothing else could install a server on a fresh computer."""
    steps: list[str] = []

    def program(command: list[str], **_: object) -> str:
        steps.append(command[1])
        return ""

    monkeypatch.setattr(packages, "fetch_missing", lambda: steps.append("packages"))
    monkeypatch.setattr(install, "build_in_use", lambda: install.BUILDS[0])
    monkeypatch.setattr(shell, "run", program)
    monkeypatch.setattr(shell, "show", program)
    install.run()
    install.show()
    assert steps == ["packages", "site.yml"] * 2


def test_a_new_server_meets_the_cluster_last() -> None:
    """A running cluster looks at it at once. What is missing then is a failure, and the server is left out for minutes.

    And the settings arrive only after it has asked for them, so in the end it has to be made to ask again.
    """
    tasks = yaml.safe_load((lab.ANSIBLE / "roles/cluster/tasks/main.yml").read_text())
    names = [task["name"] for task in tasks]
    steps = [
        "Give the agent its login",
        "Join the group and let the cluster's agent manage it",
        "Start the cluster now and at every boot",
        "Hand the group and its address over to the cluster",
        "Let a new server read the cluster's settings",
    ]
    assert [name for name in names if name in steps] == steps


def test_all_servers_are_asked_at_once_for_their_build(monkeypatch: pytest.MonkeyPatch) -> None:
    """When three were lost, each of them kept people waiting for four seconds, one after the other."""
    everybody = threading.Barrier(len(lab.SERVERS))

    def build_of(server: str) -> str:
        everybody.wait(timeout=5)
        if server != lab.RECOVERY.name:
            raise sql.SqlError(20009, "nobody answers")
        return install.BUILDS[-1]

    monkeypatch.setattr(install, "build_of", build_of)
    assert install.build_in_use() == install.BUILDS[-1]
