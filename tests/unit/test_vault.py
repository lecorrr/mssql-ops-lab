"""Secrets are made once, nobody else can read them, and nothing replaces one that is in use."""

import datetime as dt
import json
import stat
from pathlib import Path

import pytest
import yaml
from cryptography import x509

from opslab import lab, vault
from opslab.errors import LabError


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Making nine keys takes seconds, so the tests that only read share them."""
    folder = tmp_path_factory.mktemp("made") / "secrets"
    vault.create(folder)
    return folder


def certificate(folder: Path, name: str) -> x509.Certificate:
    return x509.load_pem_x509_certificate((folder / "pki" / f"{name}.crt").read_bytes())


def contents(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_a_second_run_changes_nothing(made: Path) -> None:
    before = contents(made)
    assert vault.create(made) == []
    assert contents(made) == before


def test_nobody_else_can_open_the_folder(made: Path) -> None:
    assert stat.S_IMODE(made.stat().st_mode) == 0o700


def test_only_public_files_can_be_read_by_a_container(made: Path) -> None:
    """The monitoring runs under other users. What it has to read is open, and it is inside a folder that is not."""
    open_files = {
        str(path.relative_to(made)) for path in made.rglob("*") if path.is_file() and path.stat().st_mode & 0o077
    }
    assert open_files == {"pki/ca.crt", "pki/ca.p12", "monitoring/monitoring", "monitoring/grafana_admin"}


def test_only_a_replica_may_answer_for_the_listener(made: Path) -> None:
    def names(server: str) -> list[str]:
        extension = certificate(made, server).extensions.get_extension_for_class(x509.SubjectAlternativeName)
        return extension.value.get_values_for_type(x509.DNSName)

    assert names("sql1") == ["localhost", "sql1", lab.LISTENER.name]
    assert names("sql4") == ["localhost", "sql4"]


def test_the_servers_key_to_the_store_cannot_delete(made: Path) -> None:
    identities = json.loads((made / "s3" / "identities.json").read_text(encoding="utf-8"))["identities"]
    actions = {identity["name"]: identity["actions"] for identity in identities}
    assert actions["sqlserver"] == ["Read:backups", "Write:backups", "List:backups"]


def test_new_certificates_leave_everything_else_alone(tmp_path: Path) -> None:
    folder = tmp_path / "secrets"
    vault.create(folder)
    before = contents(folder)
    renewed = vault.create(folder, renew=True)
    after = contents(folder)
    changed = {name for name in after if after[name] != before[name]}
    servers = [machine.name for machine in (*lab.SERVERS, lab.STORE, lab.BIG)]
    assert renewed == [f"certificate: {name}" for name in servers]
    # Above all not backup.pfx: every backup that was ever made needs it.
    assert changed == {f"pki/{name}.{kind}" for name in servers for kind in ("crt", "key")}


def test_a_certificate_that_runs_out_is_named(made: Path) -> None:
    ends = certificate(made, "sql1").not_valid_after_utc
    days_left = (ends - dt.datetime.now(tz=dt.UTC)).days
    assert vault.expiring(days_left - 1, made) == []
    assert f"sql1 until {ends:%d %B %Y}" in vault.expiring(days_left + 1, made)


def test_a_certificate_that_is_missing_is_named(tmp_path: Path) -> None:
    with pytest.raises(LabError, match=r"sql1\.crt is missing"):
        vault.expiring(folder=tmp_path)


def test_a_missing_password_is_added_and_the_others_stay(made: Path, tmp_path: Path) -> None:
    folder = tmp_path / "secrets"
    folder.mkdir()
    content = yaml.safe_load((made / "lab.yml").read_text(encoding="utf-8"))
    del content["passwords"]["etl"]
    (folder / "lab.yml").write_text(yaml.safe_dump(content), encoding="utf-8")
    with pytest.raises(LabError, match="is not complete"):
        vault.load(folder)
    assert "password: etl" in vault.create(folder)
    after = vault.load(folder)
    assert len(after["passwords"].pop("etl")) >= 16
    assert after["passwords"] == content["passwords"]


@pytest.mark.parametrize(
    "value", ["", "short", "has a space in it 1234", "quote'quote'quote'quote", "x" * 129, "ключ" * 5]
)
def test_a_password_that_would_break_a_statement_is_refused(value: str) -> None:
    with pytest.raises(LabError, match="the password 'etl' needs 16 to 128 characters"):
        vault.check_password("etl", value)


def test_without_secrets_the_error_says_how_to_get_them(tmp_path: Path) -> None:
    with pytest.raises(LabError, match="make secrets"):
        vault.load(tmp_path)
