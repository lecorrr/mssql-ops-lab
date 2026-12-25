"""What the website shows is what the service centre has, and nothing more than that."""

import re
import shutil
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import pytest

from opslab import lab, monitoring, replication, sql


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


def test_the_agents_are_sent_to_the_listener_from_the_server_that_published() -> None:
    """A redirect for another server would go unnoticed until the first failover."""
    with sql.connect(lab.RECOVERY.name) as session:
        rows = session.rows(
            "SELECT S.srvname AS publisher, R.redirected_publisher AS sent_to"
            " FROM distribution.dbo.MSpublications AS P"
            " INNER JOIN distribution.dbo.MSreplservers AS S ON S.srvid = P.publisher_id"
            " LEFT JOIN distribution.dbo.MSredirected_publishers AS R"
            "  ON R.original_publisher = S.srvname AND R.publisher_db = P.publisher_db"
        )
    assert [row["sent_to"] for row in rows] == [lab.LISTENER.name]


def test_nothing_else_is_different() -> None:
    assert replication.wait_until_equal(30) < 30


@pytest.mark.parametrize("server", [machine.name for machine in lab.REPLICAS])
def test_every_replica_knows_the_distributor_and_the_subscriber(server: str) -> None:
    with sql.connect(server) as session:
        assert session.value("SELECT COUNT(*) AS n FROM sys.servers WHERE is_distributor = 1") == 1
        assert session.value("SELECT COUNT(*) AS n FROM sys.servers WHERE name = %s", (lab.RECOVERY.name,)) == 1


@pytest.mark.parametrize("server", [machine.name for machine in lab.REPLICAS])
def test_the_website_does_not_wait_for_a_replica_that_is_gone(server: str) -> None:
    """Each may become the primary, and the flag counts there. The drill power-cut shows what it is good for."""
    with sql.connect(server) as session:
        assert session.rows("DBCC TRACESTATUS (1448, -1) WITH NO_INFOMSGS")[0]["Status"] == 1


def test_the_heartbeat_says_how_far_behind_the_website_is() -> None:
    with sql.connect(lab.RECOVERY.name, "dwh", user="monitoring") as session:
        assert 0 <= session.value("SELECT DelayS FROM mon.WebsiteDelay") < 180


def test_a_publication_that_the_distributor_has_forgotten_is_made_again() -> None:
    """What a new server does to it that has the name of the one that published once.

    sp_adddistributor on the new server calls exactly this procedure here. There is no error, and nothing arrives.
    """
    known = "SELECT COUNT(*) FROM distribution.dbo.MSpublications"
    with sql.connect(lab.RECOVERY.name, "distribution") as session:
        publisher = session.value(
            "SELECT S.srvname FROM dbo.MSpublications AS P"
            " INNER JOIN dbo.MSreplservers AS S ON S.srvid = P.publisher_id"
        )
        session.run("EXEC sys.sp_MSdistpublisher_cleanup @publisher = %s", (publisher,))
        assert session.value(known) == 0
    replication.deploy()
    with sql.connect(lab.RECOVERY.name) as session:
        assert session.value(known) == 1
    replication.wait_until_equal()


HALF_MADE = """
SELECT COUNT(*) AS n
FROM sys.databases
WHERE name = N'distribution' AND is_distributor = 1
    AND NOT EXISTS (SELECT 1 FROM msdb.dbo.MSdistributiondbs WHERE name = N'distribution')
"""


def _cut_off_the_distributor() -> None:
    """SQL Server has marked the database already, and does not know it yet. It neither completes nor drops that."""
    number: Future[int] = Future()

    def make() -> None:
        with sql.connect(lab.RECOVERY.name) as session:
            number.set_result(session.value("SELECT @@SPID"))
            session.run(
                "EXEC sys.sp_adddistributiondb @database = N'distribution', @data_folder = N'/sql/data',"
                " @log_folder = N'/sql/log', @security_mode = 1"
            )

    with ThreadPoolExecutor(max_workers=1) as pool, sql.connect(lab.RECOVERY.name) as session:
        making = pool.submit(make)
        monitoring.wait_for("the mark", lambda: session.value(HALF_MADE) == 1, timeout_s=30, every_s=0.01)
        session.run(f"KILL {number.result()}")
        with pytest.raises(sql.SqlError):
            making.result()
        assert session.value(HALF_MADE) == 1


def test_what_was_cut_off_is_made_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Once in the distributor, and once after five of the eight steps of the publication, where it looks complete."""
    replication._forget()
    _cut_off_the_distributor()
    shutil.copytree(replication.SCRIPTS, tmp_path, dirs_exist_ok=True)
    publication = tmp_path / "publication.sql"
    publication.write_text("".join(re.split(r"(?m)^(?=EXEC )", publication.read_text("utf-8"))[: 5 + 1]), "utf-8")
    with monkeypatch.context() as cut_off:
        cut_off.setattr(replication, "SCRIPTS", tmp_path)
        replication.deploy()
    replication.deploy()
    replication.wait_until_equal()
