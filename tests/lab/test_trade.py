"""The trade system's database: what its tables are called, whether its books balance, and whether a sale is a sale."""

import uuid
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


def test_totals_that_were_changed_by_hand_are_found(toolbox: sql.Session) -> None:
    toolbox.run("EXEC onec.CheckTotals N'trade'")
    # The error rolls all of this back.
    with pytest.raises(sql.SqlError, match="_AccumRg70: 1") as error:
        toolbox.run(
            "BEGIN TRANSACTION;"
            " UPDATE TOP (1) trade.dbo._AccumRgT74 SET _Fld73 += 1 WHERE _Period = '59991101';"
            " EXEC onec.CheckTotals N'trade';"
        )
    assert error.value.number == 55094
    toolbox.run("IF @@TRANCOUNT > 0 ROLLBACK")
    toolbox.run("EXEC onec.CheckTotals N'trade'")


def test_a_check_that_stops_in_the_middle_is_written_down_as_failed(toolbox: sql.Session) -> None:
    """Its line in the log said 'running' for ever, which is only right for a server that went down meanwhile."""
    name = f"half_{uuid.uuid4().hex[:8]}"
    toolbox.run(f"CREATE DATABASE {name}")
    try:
        # The configuration says that this register has totals, and they are not there.
        toolbox.run(f"SELECT FileName, BinaryData INTO {name}.dbo.Params FROM trade.dbo.Params")
        toolbox.run(f"CREATE TABLE {name}.dbo._AccumRg70 (_RecordKind numeric(1, 0) NOT NULL)")
        with pytest.raises(sql.SqlError):
            toolbox.run("EXEC onec.CheckTotals %s", (name,))
        assert toolbox.value("SELECT Outcome FROM ops.Run WHERE DatabaseName = %s", (name,)) == "failed"
    finally:
        toolbox.run(f"DROP DATABASE {name}")
