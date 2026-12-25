"""What the website shows is what the service centre has, and nothing more than that."""

import time
import uuid

from opslab import lab, replication, sql


def test_a_new_order_shows_on_the_website(service: sql.Session) -> None:
    number = service.value(
        "DECLARE @Number varchar(12);"
        " EXEC api.OpenOrder @FullName = N'Тест Реплікації', @Phone = '+380501112233', @SerialNumber = %s,"
        "  @ItemCode = N'00-00000001', @SoldOn = '20260901', @Problem = N'Не вмикається',"
        "  @OrderNumber = @Number OUTPUT;"
        " SELECT @Number AS Number",
        (uuid.uuid4().hex[:12],),
    )
    began = time.monotonic()
    with sql.connect(lab.RECOVERY.name, "web") as web:
        while not (found := web.rows("SELECT * FROM dbo.OrderStatus WHERE OrderNumber = %s", (number,))):
            assert time.monotonic() - began < 30, "the order never arrived"
            time.sleep(0.5)
    assert set(found[0]) == {"OrderNumber", "Status", "Meaning", "ChangedAt"}, "nothing about the customer"


def test_nothing_else_is_different() -> None:
    assert replication.wait_until_equal(30) < 30


def test_the_heartbeat_says_how_far_behind_the_website_is() -> None:
    with sql.connect(lab.RECOVERY.name, "dwh", user="monitoring") as session:
        assert 0 <= session.value("SELECT DelayS FROM mon.WebsiteDelay") < 180
