"""Has Ansible build the servers. What is as it should be is left alone, so this can be run again at any time."""

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from opslab import lab, packages, shell, sql
from opslab.errors import LabError

# Ansible reads its settings from the folder that it is started in.
FOLDER: Path = lab.ANSIBLE
# Without the server for the large database, which is there only while somebody measures.
THE_LAB = "replicas:recovery"
# It is installed together with this program. The shell knows where that is only if `uv run` has started it.
ANSIBLE = str(Path(sys.executable).with_name("ansible-playbook"))

BUILDS = tuple(packages.engine_builds())


def build_of(server: str) -> str:
    """The name in infra/packages.json of the build that is running there."""
    with sql.connect(server, login_timeout_s=3) as session:
        found = str(session.value("SELECT CONVERT(varchar(40), SERVERPROPERTY('ProductVersion'))"))
    for name, version in packages.engine_builds().items():
        if version.split("-")[0] == found:
            return name
    raise LabError(f"{server} runs {found}, and infra/packages.json does not know that build")


def build_in_use(otherwise: str = BUILDS[0]) -> str:
    """What the servers run, the newest if they differ. A primary cannot send its log to a server with an older build.

    On the first day there is nobody to ask, and it is the oldest one, so that there is something to update.
    """

    def ask(server: str) -> str | None:
        try:
            return build_of(server)
        except sql.SqlError:
            return None

    # All at once: a server that is gone lets people wait for seconds, and sometimes three of them are.
    with ThreadPoolExecutor(len(lab.SERVERS)) as pool:
        found = [build for build in pool.map(ask, [server.name for server in lab.SERVERS]) if build]
    return max(found, key=BUILDS.index, default=otherwise)


def _command(playbook: str, limit: str, values: dict[str, str]) -> list[str]:
    values = {"engine_build": build_in_use(), **values}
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
