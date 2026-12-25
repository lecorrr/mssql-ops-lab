"""Passwords, keys and certificates. They are made here once and live in secrets/, which git ignores.

Losing the folder means losing the backups, because they are encrypted with a certificate that is kept in it. A real
company would keep these in a vault. Here a copy on another disk has to do.
"""

import datetime as dt
import ipaddress
import json
import re
import secrets
from pathlib import Path
from typing import Any

import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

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
YEARS_AUTHORITY = 10
# Certificates that a client checks are replaced every year or two. The two that only SQL Server uses, for the
# endpoints and the backups, are kept as long as the authority: an old backup has to open with its own.
DAYS_SERVER = 700
DAYS_WARNING = 60
# Java wants a password even for a file that holds nothing but the authority's public certificate.
TRUST_STORE_PASSWORD = "not-a-secret"  # noqa: S105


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
    made += _certificates(folder / "pki", folder, renew=renew)
    made += _password_files(folder)
    return made


def expiring(within_days: int = DAYS_WARNING, folder: Path = lab.SECRETS) -> list[str]:
    """The servers whose certificate runs out soon.

    SQL Server knows the certificates in its databases, but not when the one it answers the network with runs out. It
    would go on with it, and every client would refuse to talk to it.
    """
    limit = dt.datetime.now(tz=dt.UTC) + dt.timedelta(days=within_days)
    found = []
    for machine in (*lab.SERVERS, lab.STORE):
        path = folder / "pki" / f"{machine.name}.crt"
        _expect(path)
        certificate = x509.load_pem_x509_certificate(path.read_bytes())
        if certificate.not_valid_after_utc < limit:
            found.append(f"{machine.name} until {certificate.not_valid_after_utc:%d %B %Y}")
    return found


def _expect(path: Path) -> None:
    """Whoever makes new passwords for a lab that is there cannot get into its servers or open its backups."""
    if not path.exists():
        raise LabError(f"{path} is missing. Bring your copy of it back, or make a new one for a new lab: make secrets")


def load(folder: Path = lab.SECRETS) -> dict[str, Any]:
    path = folder / "lab.yml"
    _expect(path)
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


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _pem(key: rsa.RSAPrivateKey) -> bytes:
    pkcs8 = serialization.PrivateFormat.PKCS8
    return key.private_bytes(serialization.Encoding.PEM, pkcs8, serialization.NoEncryption())


def _authority(folder: Path) -> tuple[x509.Certificate, rsa.RSAPrivateKey, list[str]]:
    certificate_path, key_path = folder / "ca.crt", folder / "ca.key"
    if certificate_path.exists() and key_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise LabError(f"{key_path} is not an RSA key")
        return x509.load_pem_x509_certificate(certificate_path.read_bytes()), key, []
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = dt.datetime.now(tz=dt.UTC)
    usage = x509.KeyUsage(
        digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
        key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False,
    )  # fmt: skip
    certificate = (
        x509.CertificateBuilder()
        .subject_name(_name("mssql-ops-lab authority"))
        .issuer_name(_name("mssql-ops-lab authority"))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365 * YEARS_AUTHORITY))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(usage, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write(key_path, _pem(key))
    _write(certificate_path, certificate.public_bytes(serialization.Encoding.PEM), public=True)
    return certificate, key, ["certificate: authority"]


def _names_of(machine: lab.Machine) -> list[x509.GeneralName]:
    """A replica answers under its own name and, while it is the primary, under the listener's."""
    machines = [machine, lab.LISTENER] if machine in lab.REPLICAS else [machine]
    names: list[x509.GeneralName] = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    for each in machines:
        names += [x509.DNSName(each.name), x509.IPAddress(ipaddress.ip_address(each.address))]
    return names


def _certificates(folder: Path, secrets_folder: Path, *, renew: bool) -> list[str]:
    authority, authority_key, made = _authority(folder)
    for machine in (*lab.SERVERS, lab.STORE, lab.BIG):
        path = folder / f"{machine.name}.crt"
        if path.exists() and not renew:
            continue
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        now = dt.datetime.now(tz=dt.UTC)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(_name(machine.name))
            .issuer_name(authority.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=DAYS_SERVER))
            .add_extension(x509.SubjectAlternativeName(_names_of(machine)), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(authority_key.public_key()), critical=False
            )
            .sign(authority_key, hashes.SHA256())
        )
        _write(folder / f"{machine.name}.key", _pem(key))
        _write(path, certificate.public_bytes(serialization.Encoding.PEM))
        made.append(f"certificate: {machine.name}")
    file_password = str(load(secrets_folder)["passwords"]["certificate_file"])
    made += _trust(folder, authority)
    for purpose in ("endpoint", "backup"):
        path = folder / f"{purpose}.pfx"
        if not path.exists():
            _write(path, _key_file(f"mssql-ops-lab {purpose}", file_password))
            made.append(f"certificate: {purpose}")
    return made


def _trust(folder: Path, authority: x509.Certificate) -> list[str]:
    """The authority's certificate for the two clients that do not read the system's list: FreeTDS and Java."""
    freetds, java = folder / "freetds.conf", folder / "ca.p12"
    lines = ["[global]", "encryption = require", "tds version = 7.4", "client charset = UTF-8"]
    lines += ["check certificate hostname = yes", f"ca file = {folder.resolve() / 'ca.crt'}"]
    text = "\n\t".join(lines) + "\n"
    made = []
    # The folder's path is in it, so a moved repository needs a new one.
    if not freetds.exists() or freetds.read_text(encoding="utf-8") != text:
        _write(freetds, text.encode())
        made.append("client settings: freetds")
    if not java.exists():
        encryption = serialization.BestAvailableEncryption(TRUST_STORE_PASSWORD.encode())
        entry = pkcs12.PKCS12Certificate(authority, b"mssql-ops-lab authority")
        _write(java, pkcs12.serialize_java_truststore([entry], encryption), public=True)
        made.append("client settings: java")
    return made


def _key_file(common_name: str, file_password: str) -> bytes:
    """A certificate that signs itself, with its key, in the one format CREATE CERTIFICATE reads in one go."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    now = dt.datetime.now(tz=dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(_name(common_name))
        .issuer_name(_name(common_name))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365 * YEARS_AUTHORITY))
        .sign(key, hashes.SHA256())
    )
    encryption = serialization.BestAvailableEncryption(file_password.encode())
    return pkcs12.serialize_key_and_certificates(common_name.encode(), key, certificate, None, encryption)
