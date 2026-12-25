"""Prometheus and its helpers: starting them, and asking what they see."""

import json
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from opslab import lab, shell
from opslab.errors import LabError

SERVICES = ("sql-exporter", "prometheus", "alertmanager", "mailpit", "grafana")
# The labels that say what an alert is about, in the order in which people would say it.
ABOUT = (
    "server", "node", "replica", "database", "backup", "folder", "agent_job", "package", "certificate", "kind",
    "operation", "resource", "constraint",
)  # fmt: skip
# The lab's own network. A proxy that this computer uses for the internet must not get in between.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(machine: lab.Machine, port: int, path: str, **query: str) -> Any:
    url = f"http://{machine.address}:{port}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    try:
        with _opener.open(url, timeout=10) as answer:
            return json.load(answer)
    except OSError as error:
        raise LabError(f"{machine.name} does not answer at {url}: {error}") from error


def start() -> None:
    shell.show(["docker", "compose", "up", "--detach", "--wait", "--wait-timeout", "120", "--quiet-pull", *SERVICES])
    wait_for("every target to answer", lambda: not targets_down(), timeout_s=90)


def targets_down() -> list[str]:
    targets = _get(lab.PROMETHEUS, 9090, "/api/v1/targets", state="active")["data"]["activeTargets"]
    if not targets:
        return ["nothing is watched"]
    down = [
        f"{target['labels']['job']} {target['labels']['instance']}" for target in targets if target["health"] != "up"
    ]
    return down + [f"sqlserver {name}" for name in sorted(_silent_servers())]


def _silent_servers() -> set[str]:
    answering = {labels["server"] for labels, value in ask('up{job="sqlserver"}') if value == 1}
    return {server.name for server in lab.SERVERS} - answering


def ask(query: str) -> list[tuple[dict[str, str], float]]:
    """What a query of Prometheus gives now: the labels and the value of every series."""
    result = _get(lab.PROMETHEUS, 9090, "/api/v1/query", query=query)["data"]["result"]
    return [(series["metric"], float(series["value"][1])) for series in result]


def alerts_with_runbooks() -> list[tuple[str, str, dict[str, str]]]:
    """The name, the runbook and the labels of every alert that is firing, the critical ones first.

    Not from the series ALERTS: after a restart of Prometheus that still shows for five minutes what was before it.
    """
    found = [
        alert for alert in _get(lab.PROMETHEUS, 9090, "/api/v1/alerts")["data"]["alerts"] if alert["state"] == "firing"
    ]
    found.sort(key=lambda alert: (alert["labels"]["severity"], alert["labels"]["alertname"]))
    return [(alert["labels"]["alertname"], alert["annotations"]["runbook"], alert["labels"]) for alert in found]


def mails() -> list[str]:
    """The subjects of the mails that have arrived, the newest first."""
    return [message["Subject"] for message in _get(lab.MAILBOX, 8025, "/api/v1/messages", limit="200")["messages"]]


def wait_for(what: str, condition: Callable[[], bool], *, timeout_s: float, every_s: float = 1) -> float:
    """Returns after how many seconds the condition was true."""
    began = time.monotonic()
    while not condition():
        if time.monotonic() - began > timeout_s:
            raise LabError(f"Waited {timeout_s:.0f} s for {what}, in vain.")
        time.sleep(every_s)
    return time.monotonic() - began
