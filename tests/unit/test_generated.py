"""Some files are written by this package. A change that somebody makes by hand is lost with `make generate`."""

import json
import re
from pathlib import Path

import pytest

from opslab import dashboards, lab, measurements, monitoring, ssis
from opslab.errors import LabError


@pytest.mark.parametrize(
    ("folder", "built"),
    [(ssis.FOLDER, ssis.build()), (dashboards.FOLDER, dashboards.build())],
    ids=["ssis", "dashboards"],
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


def test_every_panel_asks_for_something_and_has_its_own_number() -> None:
    for name, content in dashboards.build().items():
        panels = [panel for panel in json.loads(content)["panels"] if panel["type"] != "row"]
        assert all(target["expr"] for panel in panels for target in panel["targets"]), name
        numbers = [panel["id"] for panel in panels]
        assert len(numbers) == len(set(numbers)), name


def test_the_table_of_alerts_shows_what_each_of_them_is_about() -> None:
    rules = (lab.ROOT / "monitoring" / "prometheus" / "rules" / "alerts.yml").read_text(encoding="utf-8")
    mentioned = set(re.findall(r"\$labels\.(\w+)", rules))
    assert mentioned
    assert mentioned <= set(monitoring.ABOUT)


def test_the_numbers_in_the_documentation_are_the_measured_ones() -> None:
    pages = measurements.pages()
    assert pages
    texts = {page.name: page.read_text(encoding="utf-8") for page in pages}
    assert [name for name, text in texts.items() if measurements.filled(text) != text] == [], "run: make generate"


def test_a_table_that_nobody_can_make_is_an_error() -> None:
    with pytest.raises(LabError, match="There is no table 'weather'"):
        measurements.filled("<!-- measured: weather -->\n<!-- end -->")
    with pytest.raises(LabError, match=r"cases/nothing\.json is missing"):
        measurements.filled("<!-- measured: case nothing -->\n<!-- end -->")


def test_what_is_around_a_table_stays() -> None:
    text = "before\n<!-- measured: case readers-wait -->\nold\n<!-- end -->\nafter\n"
    new = measurements.filled(text)
    assert new.startswith("before\n<!-- measured: case readers-wait -->\n| ")
    assert new.endswith("\n<!-- end -->\nafter\n")
    assert "old" not in new
    assert measurements.filled(new) == new
