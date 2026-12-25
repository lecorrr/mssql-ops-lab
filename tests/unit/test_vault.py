"""Secrets are made once, nobody else can read them, and nothing replaces one that is in use."""

import json
import stat
from pathlib import Path

import pytest
import yaml

from opslab import vault
from opslab.errors import LabError


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Making nine keys takes seconds, so the tests that only read share them."""
    folder = tmp_path_factory.mktemp("made") / "secrets"
    vault.create(folder)
    return folder


def contents(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_a_second_run_changes_nothing(made: Path) -> None:
    before = contents(made)
    assert vault.create(made) == []
    assert contents(made) == before


def test_nobody_else_can_open_the_folder(made: Path) -> None:
    assert stat.S_IMODE(made.stat().st_mode) == 0o700


def test_the_servers_key_to_the_store_cannot_delete(made: Path) -> None:
    identities = json.loads((made / "s3" / "identities.json").read_text(encoding="utf-8"))["identities"]
    actions = {identity["name"]: identity["actions"] for identity in identities}
    assert actions["sqlserver"] == ["Read:backups", "Write:backups", "List:backups"]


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
