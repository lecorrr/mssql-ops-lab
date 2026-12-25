"""Has Ansible build the servers. What is as it should be is left alone, so this can be run again at any time."""

import os
import re
import sys
from pathlib import Path

from opslab import lab, packages, shell

# Ansible reads its settings from the folder that it is started in.
FOLDER: Path = lab.ANSIBLE
# Without the server for the large database, which is there only while somebody measures.
THE_LAB = "replicas:recovery"
# It is installed together with this program. The shell knows where that is only if `uv run` has started it.
ANSIBLE = str(Path(sys.executable).with_name("ansible-playbook"))


def _command(playbook: str, limit: str, values: dict[str, str]) -> list[str]:
    values = {**values}
    extra = [argument for name, value in values.items() for argument in ("--extra-vars", f"{name}={value}")]
    return [ANSIBLE, playbook, "--limit", limit, *extra]


def _environment() -> dict[str, str]:
    # One of Ansible's libraries warns about a kind of key that nobody here uses, on every single connection.
    return {**os.environ, "LAB_NET": lab.network(), "PYTHONWARNINGS": "ignore:DSA is deprecated"}


def show(playbook: str = "site.yml", limit: str = THE_LAB, **values: str) -> None:
    """For a person who wants to see what is being done."""
    packages.fetch_missing()
    shell.show(_command(playbook, limit, values), env=_environment(), cwd=FOLDER)


def run(playbook: str = "site.yml", limit: str = THE_LAB, **values: str) -> list[str]:
    """Without a word, unless it fails. Returns what had to be changed, and where."""
    packages.fetch_missing()
    return changes(shell.run(_command(playbook, limit, values), env=_environment(), timeout_s=3600, cwd=FOLDER))


def changes(output: str) -> list[str]:
    """Reads what Ansible says: the name of a task, and below it one line for each server."""
    found, task = [], ""
    for line in output.splitlines():
        if heading := re.match(r"(?:TASK|RUNNING HANDLER) \[(.+)\] \**$", line):
            task = heading[1]
        elif server := re.match(r"changed: \[([^\]]+)\]", line):
            found.append(f"{server[1]}: {task}")
    return list(dict.fromkeys(found))
