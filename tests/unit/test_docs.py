"""A page is only worth something at three in the morning if its commands exist and its links lead somewhere."""

import re
import shlex
from pathlib import Path

import pytest

from opslab import cli, lab

PAGES = sorted([*lab.ROOT.glob("*.md"), *lab.ROOT.glob("docs/**/*.md")])
BLOCK = re.compile(r"^```bash\n(.*?)^```$", re.DOTALL | re.MULTILINE)
INLINE = re.compile(r"`((?:uv run )?opslab [^`\n]+)`")
CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\[[^\]]*\]\(([^)#\s]+)(?:#[^)]*)?\)")


def commands(page: Path) -> list[str]:
    """Everything in the page that calls this repository's program, as somebody would type it."""
    text = page.read_text(encoding="utf-8")
    blocks = [block.strip() for block in BLOCK.findall(text)]
    found = [block for block in blocks if block.startswith("uv run opslab")]
    return found + [command for command in INLINE.findall(text) if "…" not in command]


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_every_command_exists(page: Path) -> None:
    for command in commands(page):
        words = shlex.split(command)
        arguments = words[words.index("opslab") + 1 :]
        try:
            cli.parser().parse_args(arguments)
        except SystemExit as error:
            pytest.fail(f"{page.name}: the program does not know this: {command} ({error})")


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_orders_about_the_group_are_given_in_master(page: Path) -> None:
    """SQL Server takes them from no other database, and the program connects to `dba`. Error 35208."""
    for command in commands(page):
        if re.search(r"AVAILABILITY GROUP|SET HADR", command):
            assert "--database master" in command


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_every_link_leads_to_a_file(page: Path) -> None:
    targets = [target for target in LINK.findall(page.read_text(encoding="utf-8")) if "://" not in target]
    missing = [target for target in targets if not (page.parent / target).exists()]
    assert not missing


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_a_block_holds_one_command(page: Path) -> None:
    """Whoever copies a block gets one command. With several, the second runs even if the first has failed."""
    for block in BLOCK.findall(page.read_text(encoding="utf-8")):
        lines = [line for line in block.strip().splitlines() if line.strip()]
        assert len(lines) == 1 or all(line.endswith("\\") for line in lines[:-1]), block


def test_every_runbook_is_in_the_index() -> None:
    folder = lab.ROOT / "docs" / "runbooks"
    listed = set(LINK.findall((folder / "README.md").read_text(encoding="utf-8")))
    assert {path.name for path in folder.glob("*.md")} - {"README.md"} == listed


def names_in_code(page: Path) -> set[str]:
    return set(CODE.findall(page.read_text(encoding="utf-8")))


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_every_test_that_a_page_names_exists(page: Path) -> None:
    there = {
        name
        for file in lab.ROOT.glob("tests/**/test_*.py")
        for name in re.findall(r"^def (test_\w+)", file.read_text(encoding="utf-8"), re.MULTILINE)
    }
    assert {name for name in names_in_code(page) if re.fullmatch(r"test_\w+", name)} - there == set()


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_every_procedure_that_a_page_names_exists(page: Path) -> None:
    made = {
        name.lower()
        for file in lab.ROOT.glob("db/**/*.sql")
        for name in re.findall(
            r"CREATE (?:OR ALTER )?(?:PROCEDURE|FUNCTION|VIEW|TABLE|TRIGGER) (\w+\.\w+)",
            file.read_text(encoding="utf-8"),
        )
    }
    ours = {name.split(".")[0] for name in made} - {"dbo"}
    named = {
        name for name in names_in_code(page) if re.fullmatch(r"\w+\.\w+", name) and name.split(".")[0].lower() in ours
    }
    assert {name for name in named if name.lower() not in made} == set()


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(lab.ROOT)))
def test_every_file_that_a_page_names_exists(page: Path) -> None:
    """Names with a folder of this repository in front."""
    folders = tuple(f"{path.name}/" for path in lab.ROOT.iterdir() if path.is_dir() and not path.name.startswith("."))
    made_here = ("secrets/", "packages/")  # not in the repository
    named = {name for name in names_in_code(page) if name.startswith(folders) and not name.startswith(made_here)}
    assert {name for name in named if not list(lab.ROOT.glob(name.rstrip("/")))} == set()


def test_every_alert_that_a_page_names_exists() -> None:
    rules = (lab.ROOT / "monitoring/prometheus/rules/alerts.yml").read_text(encoding="utf-8")
    alerts = set(re.findall(r"alert: (\w+)", rules))
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        first_lines = " ".join(re.findall(r"^Alerts?: .+$", text, re.MULTILINE))
        named = set(re.findall(r"`([A-Z][A-Za-z]+)`", first_lines)) | set(re.findall(r"alerts? `(\w+)`", text))
        assert named - alerts == set(), page.name
