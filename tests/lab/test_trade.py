"""The trade system's database: what its tables are called, whether its books balance, and whether a sale is a sale."""

import json
import time
import uuid
from collections.abc import Iterator

import pytest

from opslab import cashiers, lab, onec, sql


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


def test_what_cashiers_confirm_is_in_every_table(toolbox: sql.Session) -> None:
    crew = cashiers.Crew(cashiers=6, per_second=30)
    crew.start()
    time.sleep(4)
    report = crew.stop()
    assert len(report.sales) > 60
    assert not report.errors
    assert cashiers.missing(report.sales) == []
    for sale in report.sales[:5]:
        rows = toolbox.rows(
            """
            SELECT D._Fld43 AS total, L.lines, L.total AS of_lines, S.total AS of_sales, G.lines AS goods
            FROM trade.dbo._Document40 AS D
            CROSS APPLY (
                SELECT COUNT(*) AS lines, SUM(_Fld49) AS total
                FROM trade.dbo._Document40_VT44 WHERE _Document40_IDRRef = D._IDRRef
            ) AS L
            CROSS APPLY (
                SELECT SUM(_Fld84) AS total
                FROM trade.dbo._AccumRg80 WHERE _RecorderTRef = 0x00000028 AND _RecorderRRef = D._IDRRef
            ) AS S
            CROSS APPLY (
                SELECT COUNT(*) AS lines
                FROM trade.dbo._AccumRg70 WHERE _RecorderTRef = 0x00000028 AND _RecorderRRef = D._IDRRef
            ) AS G
            WHERE D._IDRRef = %s
            """,
            (sale.identity,),
        )
        assert rows[0]["total"] == rows[0]["of_lines"] == rows[0]["of_sales"]
        assert rows[0]["lines"] == rows[0]["goods"]
    toolbox.run("EXEC onec.CheckTotals N'trade'")


def test_a_lost_confirmation_does_not_become_a_second_sale() -> None:
    with sql.connect(lab.LISTENER.name, "trade", user=cashiers.USER) as session:
        place = session.rows(cashiers.SHOPS)[0]["place"]
        item = session.rows(cashiers.SHELF, (place,))[0]
        party = session.value("SELECT _IDRRef FROM dbo._Reference20 WHERE _Code = N'000000001'")
        line = {"LineNumber": 1, "Item": item["item"].hex(), "Quantity": 1, "Price": str(item["price"])}
        sale = (uuid.uuid4().bytes, "TEST-000001", place, party, json.dumps([line]))
        assert session.value(cashiers.SELL, sale) == "sold"
        assert session.value(cashiers.SELL, sale) == "was there"
        assert session.value("SELECT COUNT(*) AS n FROM dbo._Document40 WHERE _IDRRef = %s", (sale[0],)) == 1


def test_nobody_sells_what_is_not_there() -> None:
    with sql.connect(lab.LISTENER.name, "trade", user=cashiers.USER) as session:
        place = session.rows(cashiers.SHOPS)[0]["place"]
        item = session.rows(cashiers.SHELF, (place,))[0]
        party = session.value("SELECT _IDRRef FROM dbo._Reference20 WHERE _Code = N'000000001'")
        line = {"LineNumber": 1, "Item": item["item"].hex(), "Quantity": 1_000_000, "Price": "1.00"}
        sale = (uuid.uuid4().bytes, "TEST-000002", place, party, json.dumps([line]))
        assert session.value(cashiers.SELL, sale) == "not enough"
        assert session.value("SELECT COUNT(*) AS n FROM dbo._Document40 WHERE _IDRRef = %s", (sale[0],)) == 0
        assert session.value("SELECT @@TRANCOUNT AS n") == 0


def test_the_trade_system_owns_its_database_and_no_other() -> None:
    with sql.connect(lab.LISTENER.name, "trade", user=cashiers.USER) as session:
        assert session.value("SELECT IS_ROLEMEMBER('db_owner') AS yes") == 1
        with pytest.raises(sql.SqlError) as error:
            session.run("SELECT * FROM service.repair.Part")
        assert error.value.number in {916, 229}
        assert session.value("SELECT IS_SRVROLEMEMBER('sysadmin') AS yes") == 0
