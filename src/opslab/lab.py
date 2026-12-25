"""What the lab consists of: machines, addresses, ports and folders. Everything else asks here.

compose.yaml and Ansible's inventory are files of other tools and have to repeat the addresses. A test compares
all three.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from opslab.errors import LabError

ROOT = Path(__file__).resolve().parents[2]
SECRETS = ROOT / "secrets"
PACKAGES = ROOT / "packages"
ANSIBLE = ROOT / "infra" / "ansible"
MEASUREMENTS = ROOT / "measurements"

SQL_PORT = 1433
S3_PORT = 8333
BUCKET = "backups"
GROUP = "trade_ag"
# The service centre and the trade system. Both live on all three replicas.
GROUP_DATABASES = ("service", "trade")
# The name of the network's interface on this computer, so that the lab recognises its own.
BRIDGE = "mssqlops0"


@dataclass(frozen=True)
class Machine:
    name: str
    host_number: int

    @property
    def address(self) -> str:
        return f"{network()}.{self.host_number}"


REPLICAS = (Machine("sql1", 11), Machine("sql2", 12), Machine("sql3", 13))
RECOVERY = Machine("sql4", 14)
SERVERS = (*REPLICAS, RECOVERY)
# Follows the primary replica, wherever it is. Applications know this address and no other.
LISTENER = Machine("trade-ag", 20)
STORE = Machine("s3", 30)
# Not a part of the lab's daily work: `opslab big` starts it, measures and deletes it.
BIG = Machine("big", 15)
GRAFANA = Machine("grafana", 40)
PROMETHEUS = Machine("prometheus", 41)
ALERTMANAGER = Machine("alertmanager", 42)
MAILBOX = Machine("mailpit", 44)
# On the recovery server, started by timers.
CATALOG_SERVICE = "backup-catalog.service"
WAREHOUSE_SERVICE = "warehouse-load.service"


def setting(name: str, default: str) -> str:
    """From the environment or else from the file .env, which is also where docker compose looks."""
    file = ROOT / ".env"
    if name not in os.environ and file.exists():
        for line in file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip()
    return os.environ.get(name, default)


def network() -> str:
    """The first three numbers of the lab's network. LAB_NET in .env moves it if it is taken on this computer."""
    value = setting("LAB_NET", "10.77.0")
    if not re.fullmatch(r"(\d{1,3}\.){2}\d{1,3}", value) or any(int(part) > 255 for part in value.split(".")):
        raise LabError(f"LAB_NET is '{value}'. It has to be the first three numbers of a network, such as 10.77.0")
    return value


def machine(name: str) -> Machine:
    for candidate in (*SERVERS, LISTENER, STORE, BIG):
        if candidate.name == name:
            return candidate
    raise LabError(f"There is no machine called '{name}'. There are: {', '.join(m.name for m in SERVERS)}")
