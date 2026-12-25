"""Passwords, keys and certificates. They are made here once and live in secrets/, which git ignores.

Losing the folder means losing the backups, because they are encrypted with a certificate that is kept in it. A real
company would keep these in a vault. Here a copy on another disk has to do.
"""

import json
import re
import secrets
from pathlib import Path
from typing import Any

import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from opslab import lab
from opslab.errors import LabError

PASSWORDS = (
    "sa",
    "lab_dba",
    "cluster_agent",
    "monitoring",
    "onec_server",
    "service_app",
    "etl",
    "replication",
    "backup_catalog",
    "distributor_admin",
    "master_key",
    "certificate_file",
    "grafana_admin",
)
STORE_USERS = ("sqlserver", "operator")


def create(folder: Path = lab.SECRETS, *, renew: bool = False) -> list[str]:
    """Adds whatever is missing and changes nothing that is there, unless the servers' certificates are to be renewed.

    Returns what it made.
    """
    made: list[str] = []
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    made += _passwords(folder / "lab.yml")
    made += _store_identities(folder)
    made += _ssh_key(folder / "ssh")
    made += _cluster_key(folder / "cluster" / "authkey")
    made += _password_files(folder)
    return made


def load(folder: Path = lab.SECRETS) -> dict[str, Any]:
    path = folder / "lab.yml"
    if not path.exists():
        raise LabError(f"{path} is missing. Make it with: make secrets")
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(content, dict) or missing_passwords(content):
        raise LabError(f"{path} is not complete. Add what is missing with: make secrets")
    for name in PASSWORDS:
        check_password(name, str(content["passwords"][name]))
    return content


def password(name: str, folder: Path = lab.SECRETS) -> str:
    return str(load(folder)["passwords"][name])


def check_password(name: str, value: str) -> None:
    """The passwords travel through SQL text, a shell and a file format. Plain characters keep all three simple."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{16,128}", value):
        raise LabError(
            f"secrets/lab.yml: the password '{name}' needs 16 to 128 characters: letters, digits, '-', '_' and '.'"
        )


def missing_passwords(content: dict[str, Any]) -> list[str]:
    return [name for name in PASSWORDS if not content.get("passwords", {}).get(name)]


def _write(path: Path, content: bytes, *, public: bool = False) -> None:
    """For the owner only, and never half a file: a power cut must not leave an empty key behind.

    A public file is one that a container reads under another user. The folder still keeps others on this computer out.
    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.touch(mode=0o600)
    partial.write_bytes(content)
    partial.chmod(0o644 if public else 0o600)
    partial.replace(path)


def _passwords(path: Path) -> list[str]:
    content: dict[str, Any] = {}
    if path.exists():
        content = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    missing = missing_passwords(content)
    stores = content.setdefault("store", {})
    new_users = [user for user in STORE_USERS if user not in stores]
    if not missing and not new_users:
        return []
    content.setdefault("passwords", {}).update({name: f"Lab-{secrets.token_hex(16)}" for name in missing})
    stores.update(
        {user: {"access_key": secrets.token_hex(10).upper(), "secret_key": secrets.token_hex(20)} for user in new_users}
    )
    _write(path, yaml.safe_dump(content, sort_keys=False).encode())
    return [f"password: {name}" for name in missing] + [f"store key: {user}" for user in new_users]


def _store_identities(folder: Path) -> list[str]:
    """SQL Server may write, read and list. Only the operator may create a bucket or change its lock."""
    path = folder / "s3" / "identities.json"
    if path.exists():
        return []
    keys = load(folder)["store"]
    actions = {
        "sqlserver": [f"{action}:{lab.BUCKET}" for action in ("Read", "Write", "List")],
        "operator": ["Admin", "Read", "Write", "List", "Tagging"],
    }
    identities = [
        {
            "name": user,
            "credentials": [{"accessKey": keys[user]["access_key"], "secretKey": keys[user]["secret_key"]}],
            "actions": actions[user],
        }
        for user in STORE_USERS
    ]
    _write(path, json.dumps({"identities": identities}, indent=2).encode())
    return ["store: identities"]


def _password_files(folder: Path) -> list[str]:
    """For the containers of the monitoring, which read a password from a file."""
    made = []
    for name in ("monitoring", "grafana_admin"):
        path = folder / "monitoring" / name
        wanted = password(name, folder).encode()
        if not path.exists() or path.read_bytes() != wanted:
            _write(path, wanted, public=True)
            made.append(f"password file: {name}")
    return made


def _ssh_key(folder: Path) -> list[str]:
    path = folder / "id_ed25519"
    if path.exists():
        return []
    key = ed25519.Ed25519PrivateKey.generate()
    openssh = serialization.PrivateFormat.OpenSSH
    _write(path, key.private_bytes(serialization.Encoding.PEM, openssh, serialization.NoEncryption()))
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    _write(folder / "id_ed25519.pub", public + b" ansible@mssql-ops-lab\n")
    return ["ssh key"]


def _cluster_key(path: Path) -> list[str]:
    if path.exists():
        return []
    _write(path, secrets.token_bytes(256))
    return ["cluster key"]
