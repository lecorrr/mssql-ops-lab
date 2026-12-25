"""The warehouse has what the trade system has: also what was changed later, and what was committed late."""

import datetime as dt
import json
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

import pytest

from opslab import cashiers, lab, shell, sql, warehouse
from opslab.errors import LabError

DAY = dt.date(2026, 12, 1)


@pytest.fixture(scope="module", autouse=True)
def _nobody_else_loads() -> Iterator[None]:
    """The timer would start a load in the middle of a test."""
    warehouse.run_every_five_minutes(on=False)
    yield
    warehouse.run_every_five_minutes(on=True)


@pytest.fixture
def dwh() -> Iterator[sql.Session]:
    with sql.connect(lab.RECOVERY.name, "dwh") as session:
        yield session


def _sale(session: sql.Session, shop: int) -> tuple[sql.Value, ...]:
    place = session.rows(cashiers.SHOPS)[shop]["place"]
    item = session.rows(cashiers.SHELF, (place,))[0]["item"]
    party = session.value("SELECT _IDRRef FROM dbo._Reference20 WHERE _Code = N'000000001'")
    basket = json.dumps([{"LineNumber": 1, "Item": item.hex(), "Quantity": 1, "Price": "100.00"}])
    return uuid.uuid4().bytes, "TEST-DWH", place, party, basket


def _last_price_list(session: sql.Session) -> sql.Row:
    return session.rows("SELECT TOP (1) * FROM etl.Run WHERE Package = 'SupplierPrices' ORDER BY RunId DESC")[0]


@dataclass
class TwoLoads:
    """A load takes half a minute, so all the tests look at the same two."""

    after_first: dict[str, int]
    after_second: dict[str, int]
    good_file: sql.Row
    known: list[sql.Row]
    prices_after_first: int
    error_of_second: str


@pytest.fixture(scope="module")
def loads(_nobody_else_loads: None) -> Iterator[TwoLoads]:
    listener, warehouse_server = lab.LISTENER.name, lab.RECOVERY.name
    with (
        sql.connect(listener, "trade") as trade,
        sql.connect(listener, "trade") as slow,
        sql.connect(warehouse_server, "dwh") as dwh,
    ):

        def lines() -> dict[str, int]:
            query = "SELECT COUNT(*) AS n FROM fact.Sale WHERE DocumentRef = %s"
            return {name: dwh.value(query, (sale[0],)) for name, sale in documents.items()}

        documents = {"changed": _sale(trade, shop=0), "late": _sale(trade, shop=0), "early": _sale(trade, shop=1)}
        assert trade.value(cashiers.SELL, documents["changed"]) == "sold"
        # This one gets its row version now and is committed after the first load.
        slow.run("BEGIN TRANSACTION")
        assert slow.value(cashiers.SELL, documents["late"]) == "sold"
        # And this one has a higher version, and is committed first.
        assert trade.value(cashiers.SELL, documents["early"]) == "sold"

        known = dwh.rows("SELECT TOP (40) ItemKey, Article, Name FROM dim.Item WHERE Article <> N'' ORDER BY ItemKey")
        rows = [(item["Article"], item["Name"], Decimal("1250.50"), DAY) for item in known]
        content = warehouse.price_list([*rows, ("НЕМАЄ-ТАКОГО", "Товар; якого нема", Decimal("10.00"), DAY)])
        content += "ABC;Дриль;дорого;01.12.2026\r\n".encode(warehouse.ENCODING)
        warehouse.receive("prices_test.csv", content)
        warehouse.load()
        after_first, good_file = lines(), _last_price_list(dwh)
        prices = dwh.value("SELECT COUNT(*) AS n FROM fact.SupplierPrice")

        slow.run("COMMIT")
        cancelled = documents["changed"][0]
        trade.run(
            "BEGIN TRANSACTION;"
            " UPDATE dbo._Document40 SET _Posted = 0x00 WHERE _IDRRef = %s;"
            " DELETE FROM dbo._AccumRg80 WHERE _RecorderTRef = 0x00000028 AND _RecorderRRef = %s;"
            " COMMIT",
            (cancelled, cancelled),
        )
        nonsense = [(f"X-{number}", "?", Decimal(1), DAY) for number in range(20)]
        warehouse.receive("prices_broken.csv", warehouse.price_list(nonsense))
        with pytest.raises(LabError) as error:
            warehouse.load()
        refused = _last_price_list(dwh)["RunId"]
        try:
            yield TwoLoads(after_first, lines(), good_file, known, prices, str(error.value))
        finally:
            # A refused price list is an alert until a good one comes. Nobody will send one here.
            dwh.run(
                "DELETE FROM etl.RejectedRow WHERE RunId = %s; DELETE FROM etl.Run WHERE RunId = %s", (refused, refused)
            )


def test_a_sale_that_was_committed_late_is_not_lost(loads: TwoLoads) -> None:
    assert loads.after_first["late"] == 0
    # It was there, but reading past the open one would have been the end of the open one.
    assert loads.after_first["early"] == 0
    assert loads.after_second["late"] == loads.after_second["early"] == 1


def test_a_sale_that_was_cancelled_leaves_the_warehouse(loads: TwoLoads) -> None:
    assert (loads.after_first["changed"], loads.after_second["changed"]) == (1, 0)


def test_the_warehouse_agrees_with_the_register_in_every_month(loads: TwoLoads) -> None:
    assert loads.after_second, "both loads have run"
    assert warehouse.differences() == {}


def test_people_who_sell_do_not_spoil_the_comparison(loads: TwoLoads, dwh: sql.Session) -> None:
    """After a disaster the warehouse is filled and checked while the shops are open again."""
    assert loads.after_second, "both loads have run"
    with sql.connect(lab.LISTENER.name, "trade") as trade:
        assert trade.value(cashiers.SELL, _sale(trade, shop=0)) == "sold"
    assert warehouse.differences() == {}, "what the last load could not see yet is no difference"
    # But a line that it should have is one.
    line = dwh.rows("SELECT TOP (1) DocumentRef, LineNumber, SoldOn, Amount FROM fact.Sale ORDER BY SoldOn DESC")[0]
    key = "WHERE DocumentRef = %s AND LineNumber = %s"
    dwh.run(f"UPDATE fact.Sale SET Amount += 1 {key}", (line["DocumentRef"], line["LineNumber"]))
    try:
        assert list(warehouse.differences()) == [f"{line['SoldOn']:%Y-%m}"]
    finally:
        dwh.run(f"UPDATE fact.Sale SET Amount -= 1 {key}", (line["DocumentRef"], line["LineNumber"]))


def test_a_price_list_is_taken_without_the_lines_that_make_no_sense(loads: TwoLoads, dwh: sql.Session) -> None:
    run = loads.good_file
    assert (run["FileName"], run["Outcome"]) == ("prices_test.csv", "succeeded")
    assert (run["RowsRead"], run["RowsRejected"]) == (42, 2)
    prices = dwh.rows(
        "SELECT Price, ValidFrom FROM fact.SupplierPrice WHERE ItemKey = %s", (loads.known[0]["ItemKey"],)
    )
    assert {"Price": Decimal("1250.50"), "ValidFrom": DAY} in prices
    rejected = dwh.rows(
        "SELECT Reason, Line FROM etl.RejectedRow WHERE RunId = %s ORDER BY RejectedRowId", (run["RunId"],)
    )
    assert rejected[0]["Reason"].startswith("a value that cannot be read")
    assert "Дриль;дорого" in rejected[0]["Line"]
    assert rejected[1]["Reason"] == "an article that nobody here knows"
    assert rejected[1]["Line"] == "НЕМАЄ-ТАКОГО;Товар; якого нема;10.00;2026-12-01"


def test_a_file_that_is_mostly_nonsense_is_refused_whole(loads: TwoLoads, dwh: sql.Session) -> None:
    assert "20 of 20 lines make no sense" in loads.error_of_second
    assert _last_price_list(dwh)["Outcome"] == "failed"
    assert dwh.value("SELECT COUNT(*) AS n FROM fact.SupplierPrice") == loads.prices_after_first


def _files(folder: str) -> str:
    return shell.on_server(lab.RECOVERY.name, f"ls -A /srv/etl/{folder}")


def test_a_price_list_waits_when_the_rest_does_not_work(dwh: sql.Session) -> None:
    """There is nothing wrong with it. If it were refused then, nobody would load it any more."""
    before = _last_price_list(dwh)["RunId"]
    away = "mv /opt/etl/Dimensions.dtsx /opt/etl/away.dtsx"
    back = "mv /opt/etl/away.dtsx /opt/etl/Dimensions.dtsx"
    shell.on_server(lab.RECOVERY.name, away)
    try:
        warehouse.receive("prices_waiting.csv", warehouse.price_list([("X-1", "?", Decimal(1), DAY)]))
        with pytest.raises(LabError):
            warehouse.load()
        assert _files("inbox") == "prices_waiting.csv\n"
        assert _last_price_list(dwh)["RunId"] == before
    finally:
        shell.on_server(lab.RECOVERY.name, f"{back}; rm --force /srv/etl/inbox/prices_waiting.csv")


def test_a_price_list_that_was_cut_off_is_loaded_by_the_next_run(dwh: sql.Session) -> None:
    """`make stop` in the wrong second took 90 seconds, and the list that was being read was never seen again."""
    known = dwh.rows("SELECT TOP (1) Article, Name FROM dim.Item WHERE Article <> N'' ORDER BY ItemKey")[0]
    row = (known["Article"], known["Name"], Decimal("1250.50"), DAY)
    warehouse.receive("prices_cut.csv", warehouse.price_list([row]))
    reading = "for _ in $(seq 1200); do [ -e /srv/etl/work/prices_cut.csv ] && exit; sleep 0.1; done; exit 1"
    shell.on_server(lab.RECOVERY.name, f"systemctl start --no-block {lab.WAREHOUSE_SERVICE}; {reading}", timeout_s=180)
    began = time.monotonic()
    shell.on_server(lab.RECOVERY.name, f"systemctl stop {lab.WAREHOUSE_SERVICE}")
    assert time.monotonic() - began < 20, "SQL Server cannot stop before the load has"
    assert _files("work") == "prices_cut.csv\n"

    warehouse.load()
    run = _last_price_list(dwh)
    assert (run["FileName"], run["Outcome"]) == ("prices_cut.csv", "succeeded")
    assert _files("work") == ""


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM fact.Sale",
        "INSERT INTO dim.Shop (ShopRef) VALUES (0x01)",
        "EXEC etl.StartOver",
        "UPDATE etl.Run SET UpToVersion = 0",
    ],
)
def test_the_packages_cannot_change_facts_by_themselves(statement: str) -> None:
    with sql.connect(lab.RECOVERY.name, "dwh", user="etl") as session, pytest.raises(sql.SqlError) as error:
        session.run(statement)
    assert error.value.number == 229


@pytest.fixture
def scratch(dwh: sql.Session) -> Iterator[sql.Session]:
    """Whatever a test does to the warehouse here is taken back."""
    dwh.run("BEGIN TRANSACTION")
    yield dwh
    dwh.run("IF @@TRANCOUNT > 0 ROLLBACK")


def _start_after(session: sql.Session, last_fork: str, fork: str) -> int:
    session.run(
        "INSERT INTO etl.Run (Package, Outcome, FromVersion, UpToVersion, SourceFork)"
        " VALUES ('Sales', 'succeeded', 0, 5000, %s);"
        " INSERT INTO etl.Run (Package) VALUES ('Sales')",
        (last_fork,),
    )
    run = session.value("SELECT MAX(RunId) FROM etl.Run")
    return int(session.value("EXEC etl.FindStart @RunId = %s, @SourceFork = %s", (run, fork)))


def test_the_next_load_goes_on_where_the_last_one_ended(scratch: sql.Session) -> None:
    fork = str(uuid.uuid4())
    assert _start_after(scratch, fork, fork) == 5000


def test_after_a_restore_of_the_source_everything_is_read_again(scratch: sql.Session) -> None:
    """The restored source gives out row versions again that the warehouse has seen, so it cannot go on from there."""
    assert _start_after(scratch, str(uuid.uuid4()), str(uuid.uuid4())) == 0
    assert scratch.value("SELECT COUNT_BIG(*) FROM fact.Sale") > 0
    scratch.run(
        "DECLARE @RunId int = (SELECT MAX(RunId) FROM etl.Run); TRUNCATE TABLE stage.Sale;"
        " EXEC etl.PutSales @RunId = @RunId, @UpToVersion = 10, @RowsRead = 0"
    )
    assert scratch.value("SELECT COUNT_BIG(*) FROM fact.Sale") == 0, (
        "sales are left that the source may not have any more"
    )


def test_a_load_that_did_not_ask_where_to_begin_is_refused(scratch: sql.Session) -> None:
    with pytest.raises(sql.SqlError) as error:
        scratch.run(
            "INSERT INTO etl.Run (Package) VALUES ('Sales'); DECLARE @RunId int = SCOPE_IDENTITY();"
            " EXEC etl.PutSales @RunId = @RunId, @UpToVersion = 10, @RowsRead = 0"
        )
    assert error.value.number == 57005


def test_old_months_go_as_whole_partitions(dwh: sql.Session) -> None:
    """In a transaction that is rolled back: the facts of the lab are younger than a year."""
    with pytest.raises(sql.SqlError) as error:
        dwh.run("EXEC etl.DropMonths @Before = '20991231'")
    assert error.value.number == 57009
    dwh.run("BEGIN TRANSACTION")
    dwh.run(
        "EXEC etl.EnsurePartitions '20200101', '20200630';"
        " INSERT INTO fact.Sale"
        " (SoldOn, SoldAt, ShopKey, ItemKey, CustomerKey, Quantity, Amount, DocumentRef, LineNumber)"
        " SELECT D.SoldOn, D.SoldOn, 1, 1, 1, 1, 1, 0x01, ROW_NUMBER() OVER (ORDER BY D.SoldOn)"
        " FROM (VALUES (CONVERT(date, '20200115')), ('20200215'), ('20200315'), ('20200415')) AS D (SoldOn)"
    )
    before = dwh.value("SELECT COUNT_BIG(*) AS n FROM fact.Sale")
    dwh.run("EXEC etl.DropMonths @Before = '20200301'")
    left = dwh.rows("SELECT SoldOn FROM fact.Sale WHERE SoldOn < '20210101' ORDER BY SoldOn")
    after = dwh.value("SELECT COUNT_BIG(*) AS n FROM fact.Sale")
    dwh.run("ROLLBACK")
    assert [row["SoldOn"].month for row in left] == [3, 4]
    assert before - after == 2


def test_the_usage_reports_get_only_the_time_that_nobody_else_needs() -> None:
    """The Developer edition does not let anybody switch them off. They took most of a core, day and night."""
    policies = shell.on_server(lab.RECOVERY.name, "pgrep ssis-telemetry | xargs --max-args 1 chrt --pid").splitlines()
    assert [line for line in policies if "policy" in line and "SCHED_IDLE" not in line] == []
    assert any("SCHED_IDLE" in line for line in policies)
