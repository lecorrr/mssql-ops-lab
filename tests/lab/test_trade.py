"""The trade system's database: what its tables are called, whether its books balance, and whether a sale is a sale."""

from collections.abc import Iterator

import pytest

from opslab import lab, onec, sql


@pytest.fixture(scope="module", autouse=True)
def _there_is_a_history() -> None:
    with sql.connect(lab.LISTENER.name) as session:
        if session.value("SELECT DB_ID(N'trade') AS id") is None:
            pytest.fail("There is no trade database. Make it with: make load")


@pytest.fixture
def toolbox() -> Iterator[sql.Session]:
    """The dba database on the primary, where trade can be written to."""
    with sql.connect(lab.LISTENER.name, "dba") as session:
        yield session


def test_every_table_gets_its_name_from_the_configuration(toolbox: sql.Session) -> None:
    expected = {}
    for thing in onec.CONFIGURATION:
        expected[thing.table] = thing.name
        if thing.part:
            expected[f"{thing.table}_VT{thing.part.number}"] = f"{thing.name}.{thing.part.name}"
        if thing.totals:
            expected[f"_{thing.totals[0]}{thing.totals[1]}"] = f"{thing.name} (totals)"
    found = {row["TableName"]: row["ObjectName"] for row in toolbox.rows("EXEC onec.ShowObjects N'trade'")}
    assert found == expected


def test_every_field_gets_a_name(toolbox: sql.Session) -> None:
    fields = {
        row["ColumnName"]: row["Meaning"] for row in toolbox.rows("EXEC onec.ShowFields N'trade', N'_Document40_VT44'")
    }
    assert fields["_Fld46RRef"] == "Номенклатура"
    assert fields["_Fld49"] == "Сума"
    assert fields["_Document40_IDRRef"] == "the document it belongs to"
    for table in toolbox.rows("EXEC onec.ShowObjects N'trade'"):
        for field in toolbox.rows("EXEC onec.ShowFields N'trade', %s", (table["TableName"],)):
            assert field["Meaning"], f"{table['TableName']}.{field['ColumnName']}"


@pytest.mark.parametrize(
    ("call", "number"),
    [
        ("ShowObjects N'service'", 55091),
        ("ShowObjects N'nosuch'", 55071),
        ("ShowFields N'trade', N'_Document41'", 55092),
    ],
)
def test_what_is_not_there_is_an_error(toolbox: sql.Session, call: str, number: int) -> None:
    with pytest.raises(sql.SqlError) as error:
        toolbox.run(f"EXEC onec.{call}")
    assert error.value.number == number
