"""A package is only used if it is exactly the one that was locked."""

import gzip
import hashlib
import re
from pathlib import Path

import pytest

from opslab import packages
from opslab.errors import LabError


def offered(folder: Path, content: bytes, sha256: str | None = None) -> packages.Package:
    source = folder / "source"
    source.mkdir()
    file = source / "engine.deb"
    file.write_bytes(content)
    return packages.Package("engine", "1", file.as_uri(), sha256 or hashlib.sha256(content).hexdigest())


def test_a_good_file_is_downloaded_once(tmp_path: Path) -> None:
    package = offered(tmp_path, b"content")
    assert packages.fetch(package, tmp_path) is True
    assert (tmp_path / "engine.deb").read_bytes() == b"content"
    assert packages.fetch(package, tmp_path) is False


def test_a_damaged_copy_is_downloaded_again(tmp_path: Path) -> None:
    package = offered(tmp_path, b"content")
    (tmp_path / "engine.deb").write_bytes(b"")  # what a power cut leaves behind
    assert packages.fetch(package, tmp_path) is True
    assert (tmp_path / "engine.deb").read_bytes() == b"content"


@pytest.mark.parametrize("is_there", [True, False])
def test_only_what_is_missing_is_fetched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, is_there: bool) -> None:
    """Whoever installs asks each time, and reading a gigabyte only for the checksums can take ten seconds."""
    package = offered(tmp_path, b"content")
    monkeypatch.setattr(packages, "locked", lambda: [package])
    if is_there:
        (tmp_path / package.file_name).write_bytes(b"was checked when it came")
    packages.fetch_missing(tmp_path)
    assert (tmp_path / package.file_name).read_bytes() == (b"was checked when it came" if is_there else b"content")


def test_another_file_than_the_locked_one_is_not_kept(tmp_path: Path) -> None:
    package = offered(tmp_path, b"something else", sha256="0" * 64)
    with pytest.raises(LabError, match=r"engine\.deb: the checksum does not match"):
        packages.fetch(package, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["source"]


def test_a_file_that_is_gone_is_named(tmp_path: Path) -> None:
    package = packages.Package("engine", "1", (tmp_path / "gone.deb").as_uri(), "0" * 64)
    with pytest.raises(LabError, match=r"Could not download file://.*gone\.deb"):
        packages.fetch(package, tmp_path)


def test_the_compressed_program_is_unpacked_and_can_be_run(tmp_path: Path) -> None:
    (tmp_path / "exporter.gz").write_bytes(gzip.compress(b"#!/bin/sh\n"))
    packages.unpack(tmp_path)
    program = tmp_path / "exporter"
    assert program.read_bytes() == b"#!/bin/sh\n"
    assert program.stat().st_mode & 0o111


def test_the_lock_has_both_builds_with_their_cluster_agent() -> None:
    """opslab patch goes from the first build to the second and back, and the agent has to go with it."""
    builds = packages.engine_builds()
    assert list(builds) == ["installed", "update"]
    locked = {(package.name, package.version): package.sha256 for package in packages.locked()}
    for build in builds.values():
        assert {("mssql-server", build), ("mssql-server-ha", build)} <= locked.keys()
    assert all(re.fullmatch("[0-9a-f]{64}", sha256) for sha256 in locked.values())


def test_every_locked_file_comes_from_microsoft_or_the_exporters_project() -> None:
    hosts = {package.url.split("/")[2] for package in packages.locked()}
    assert hosts == {"packages.microsoft.com", "github.com"}
