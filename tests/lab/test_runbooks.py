"""The statements in the runbooks, against the real servers. Nobody should learn at night that a column was renamed."""

import re
import shlex
from pathlib import Path

import pytest

from opslab import cli, databases, lab, sql

FOLDER = lab.ROOT / "docs" / "runbooks"
# Placeholders for what the reader finds out first, and what only somebody with a damaged server may do.
NOT_HERE = ("KILL ", "DELETE FROM msdb.dbo.suspect_pages", "SET HADR OFF", "DROP DATABASE")
# Orders that change nothing as long as all is well. So they can be given here, and not only looked at.
HARMLESS = ("SET HADR RESUME", "SECONDARIES_TO_COMMIT = 1", "SEEDING_MODE = AUTOMATIC", "DBCC TRACE")
PROCEDURE = re.compile(r"EXEC (?:(?P<database>\w+)\.)?(?P<name>\w+\.\w+)(?P<arguments>[^;]*)")


def _statements() -> list[tuple[str, str, str, str]]:
    """Page, server, database and statement of every `opslab sql` in the runbooks."""
    found = []
    for page in sorted(FOLDER.glob("*.md")):
        for line in page.read_text(encoding="utf-8").splitlines():
            if line.startswith("uv run opslab sql "):
                asked = cli.parser().parse_args(shlex.split(line)[3:])
                found.append((page.stem, asked.server, asked.database, asked.statement))
    return found


STATEMENTS = _statements()


@pytest.mark.parametrize(
    ("server", "database", "statement"),
    [
        pytest.param(*rest, id=page)
        for page, *rest in STATEMENTS
        if rest[2].startswith("SELECT") or any(text in rest[2] for text in HARMLESS)
    ],
)
def test_a_statement_works(server: str, database: str, statement: str) -> None:
    if "trade_delayed" in statement:
        pytest.skip("a new lab has no delayed copy yet")
    with sql.connect(server, database, timeout_s=60) as session:
        session.rows(statement)


@pytest.mark.parametrize(
    ("server", "database", "statement"),
    [
        pytest.param(*rest, id=page)
        for page, *rest in STATEMENTS
        if not rest[2].startswith("SELECT") and not any(text in rest[2] for text in NOT_HERE + HARMLESS)
    ],
)
def test_a_procedure_exists_and_knows_its_parameters(server: str, database: str, statement: str) -> None:
    calls = list(PROCEDURE.finditer(statement))
    assert calls, f"Is this a procedure? {statement}"
    with sql.connect(server, database) as session:
        for call in calls:
            where = f"{call['database']}.sys" if call["database"] else "sys"
            name = f"{call['database'] + '.' if call['database'] else ''}{call['name']}"
            rows = session.rows(f"SELECT name FROM {where}.all_parameters WHERE object_id = OBJECT_ID(%s)", (name,))
            assert session.value("SELECT OBJECT_ID(%s) AS id", (name,)), f"{name} is not on {server} in {database}"
            if call["name"].startswith("sys."):
                continue  # what SQL Server brings itself does not always say which parameters it has
            known = {row["name"].lower() for row in rows}
            named = {found.lower() for found in re.findall(r"(@\w+) =", call["arguments"])}
            assert named <= known, f"{name} has no {named - known}"
            without_name = [part for part in call["arguments"].split(",") if part.strip() and "@" not in part]
            assert len(without_name) <= len(known)


def test_the_toolbox_is_what_the_commands_use_by_default() -> None:
    assert databases.TOOLBOX in {database for _, _, database, _ in STATEMENTS}
    assert Path(FOLDER / "README.md").is_file()
