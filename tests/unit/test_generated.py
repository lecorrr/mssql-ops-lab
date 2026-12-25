"""Some files are written by this package. A change that somebody makes by hand is lost with `make generate`."""

from pathlib import Path

import pytest

from opslab import ssis


@pytest.mark.parametrize(
    ("folder", "built"),
    [(ssis.FOLDER, ssis.build())],
    ids=["ssis"],
)
def test_the_files_are_what_the_program_makes(folder: Path, built: dict[str, str]) -> None:
    there = {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir() if path.is_file()}
    assert sorted(there) == sorted(built)
    assert [name for name, content in built.items() if there[name] != content] == [], "run: make generate"


def test_a_package_is_the_same_every_time() -> None:
    """Its identities come from the names in it. Chance would make every build look like a change."""
    assert ssis.build() == ssis.build()


def test_no_password_is_in_a_package() -> None:
    for name, content in ssis.build().items():
        assert "Password=" not in content or "{{" in content.split("Password=")[1][:4], name
