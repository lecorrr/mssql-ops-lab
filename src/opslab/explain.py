"""What the trade system's tables are really called. The answer comes from the database itself, see onec in db/dba."""

from collections.abc import Sequence

from opslab import databases, history, lab, sql

Answer = tuple[Sequence[str], list[Sequence[object]]]


def objects() -> Answer:
    """Every table with its size and the name that people know it by."""
    return _ask("ShowObjects", {"DatabaseName": history.DATABASE})


def fields(table: str) -> Answer:
    return _ask("ShowFields", {"DatabaseName": history.DATABASE, "TableName": table})


def _ask(procedure: str, parameters: dict[str, str]) -> Answer:
    """On a replica that takes reports. It reads the whole configuration, which the primary has no use for."""
    named = ", ".join(f"@{name} = %s" for name in parameters)
    with sql.connect(lab.LISTENER.name, history.DATABASE, read_only=True) as session:
        rows = session.rows(f"EXEC {databases.TOOLBOX}.onec.{procedure} {named}", tuple(parameters.values()))
    header = tuple(rows[0]) if rows else ("nothing",)
    return header, [tuple(row.values()) for row in rows]
