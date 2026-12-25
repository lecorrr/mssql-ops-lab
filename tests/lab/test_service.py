"""The service centre's rules, each one broken on purpose."""

import uuid

import pytest

from opslab import sql

OPEN = """
DECLARE @Number varchar(12);
EXEC api.OpenOrder @FullName = N'Тестова Людина', @Phone = %s, @SerialNumber = %s, @ItemCode = N'00-00000001',
    @SoldOn = %s, @Problem = N'Не вмикається', @OrderNumber = @Number OUTPUT;
SELECT @Number AS Number;
"""


def new_phone() -> str:
    return f"+380{uuid.uuid4().int % 10**9:09d}"


def open_order(service: sql.Session, serial: str | None = None, sold_on: str | None = "2026-01-15") -> str:
    return str(service.value(OPEN, (new_phone(), serial or uuid.uuid4().hex[:20], sold_on)))


def move(service: sql.Session, number: str, *states: str) -> None:
    for state in states:
        service.run("EXEC api.MoveOrder %s, %s", (number, state))


def test_an_order_goes_from_the_counter_back_to_its_owner(service: sql.Session, service_admin: sql.Session) -> None:
    number = open_order(service)
    move(service, number, "diagnosed", "repairing", "ready", "returned")

    history = service.rows("EXEC api.ShowOrder %s", (number,))
    assert [step["ToStatus"] for step in history] == ["returned", "ready", "repairing", "diagnosed", "received"]
    published = service_admin.rows("SELECT Status, Meaning FROM web.OrderStatus WHERE OrderNumber = %s", (number,))
    assert published == [{"Status": "returned", "Meaning": "Видано"}]


@pytest.mark.parametrize("path", [("ready",), ("diagnosed", "received"), ("diagnosed", "refused", "repairing")])
def test_an_order_cannot_skip_a_state_go_back_or_be_reopened(service: sql.Session, path: tuple[str, ...]) -> None:
    number = open_order(service)
    *allowed, forbidden = path
    move(service, number, *allowed)
    with pytest.raises(sql.SqlError) as error:
        move(service, number, forbidden)
    assert error.value.number in {56001, 56012}


def test_a_device_is_in_one_repair_at_a_time(service: sql.Session, service_admin: sql.Session) -> None:
    serial = uuid.uuid4().hex[:20]
    open_order(service, serial)
    with pytest.raises(sql.SqlError) as error:
        open_order(service, serial)
    assert error.value.number == 56011

    # And nobody gets round it by writing to the table.
    copy = """
        INSERT INTO repair.RepairOrder (CustomerId, DeviceId, Problem, UnderGuarantee)
        SELECT O.CustomerId, O.DeviceId, O.Problem, 0
        FROM repair.RepairOrder AS O INNER JOIN repair.Device AS D ON D.DeviceId = O.DeviceId WHERE D.SerialNumber = %s
    """
    with pytest.raises(sql.SqlError, match="UQ_RepairOrder_OneOpenPerDevice"):
        service_admin.run(copy, (serial,))


@pytest.mark.parametrize(
    ("sold_on", "free"),
    [("2026-01-15", True), ("2019-01-15", False), (None, False)],
    ids=["in time", "too late", "no receipt"],
)
def test_the_guarantee_decides_who_pays(
    service: sql.Session, service_admin: sql.Session, sold_on: str | None, free: bool
) -> None:
    number, part = open_order(service, sold_on=sold_on), uuid.uuid4().hex[:12]
    service_admin.run("INSERT INTO repair.Part (Code, Name, Price, InStock) VALUES (%s, N'Щітка', 40.50, 10)", (part,))
    move(service, number, "diagnosed", "repairing")
    service.run("EXEC api.UsePart %s, %s, 2", (number, part))

    cost = service_admin.rows(
        "SELECT C.* FROM repair.RepairOrder AS O CROSS APPLY repair.OrderCost(O.OrderId) AS C WHERE O.OrderNumber = %s",
        (number,),
    )[0]
    assert float(cost["PartsCost"]) == 81.0
    assert float(cost["CustomerPays"]) == (0.0 if free else 81.0)


def test_parts_leave_the_stock_and_cannot_be_used_twice(service: sql.Session, service_admin: sql.Session) -> None:
    number, part = open_order(service), uuid.uuid4().hex[:12]
    service_admin.run("INSERT INTO repair.Part (Code, Name, Price, InStock) VALUES (%s, N'Кабель', 95, 3)", (part,))
    move(service, number, "diagnosed", "repairing")
    service.run("EXEC api.UsePart %s, %s, 2", (number, part))
    with pytest.raises(sql.SqlError) as error:
        service.run("EXEC api.UsePart %s, %s, 2", (number, part))
    assert error.value.number == 56015

    in_stock = "SELECT InStock FROM repair.Part WHERE Code = %s"
    assert service_admin.value(in_stock, (part,)) == 1
    # Several rows in one statement: a trigger that expects one row would give back only one of them.
    service_admin.run(
        "DELETE U FROM repair.OrderPart AS U INNER JOIN repair.Part AS P ON P.PartId = U.PartId WHERE P.Code = %s",
        (part,),
    )
    assert service_admin.value(in_stock, (part,)) == 3


def test_the_history_is_not_rewritten(service: sql.Session, service_admin: sql.Session) -> None:
    open_order(service)
    with pytest.raises(sql.SqlError) as error:
        service_admin.run("DELETE FROM repair.StatusChange")
    assert error.value.number == 56002


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT FullName, Phone FROM repair.Customer",
        "UPDATE repair.Part SET Price = 0",
        "SELECT * FROM web.OrderStatus",
    ],
)
def test_the_program_reaches_the_tables_through_the_procedures_only(service: sql.Session, statement: str) -> None:
    with pytest.raises(sql.SqlError, match="permission was denied"):
        service.run(statement)
