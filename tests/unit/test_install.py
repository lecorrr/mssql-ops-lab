"""What the playbook has changed is read from what it says, because that is where a needless restart shows first."""

import os
import subprocess

from opslab import install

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
