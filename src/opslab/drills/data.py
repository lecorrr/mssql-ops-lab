"""Servers that work, and data that does not: changed by mistake, or damaged on a disk."""

import json
import shlex
import time

from opslab import backups, databases, group, lab, shell, sql
from opslab.drills.common import others, sales
from opslab.errors import LabError
from opslab.story import Story

# The register of prices, as the platform's names go: _Fld91 is the item and _Fld92 the price.
PRICES = """
SELECT
    CONVERT(varchar(32), _Fld91RRef, 2) AS item, CONVERT(varchar(19), _Period, 126) AS period,
    CONVERT(varchar(20), _Fld92) AS price
FROM dbo._InfoRg90
"""
WRONG = "1.00"
# Only what is still wrong. A price that somebody has set right in the meantime stays.
BRING_BACK = f"""
UPDATE P
SET _Fld92 = W.price
FROM dbo._InfoRg90 AS P
INNER JOIN OPENJSON(%s) WITH (item varchar(32), period datetime2(0), price numeric(15, 2)) AS W
    ON P._Fld91RRef = CONVERT(binary(16), W.item, 2) AND P._Period = W.period
WHERE P._Fld92 = {WRONG} AND W.price <> {WRONG}
"""
BATCH = 5000
type Prices = dict[tuple[str, str], str]


def bad_update(story: Story) -> None:
    """Somebody means one price and changes them all, because the WHERE is missing"""
    with sql.connect(lab.LISTENER.name, "trade") as session:
        before = _prices(session)
    with sales(story, outages=0):
        with sql.connect(lab.LISTENER.name, "trade") as session:
            last_good = session.value("SELECT SYSDATETIME()")
            time.sleep(1)
            session.run(f"UPDATE dbo._InfoRg90 SET _Fld92 = {WRONG}")
        story.restart_clock(f"all {len(before)} prices in the trade system are {WRONG}")

        try:
            backups.back_up("LOG", "trade")
            backups.refresh_catalog()
            story.tell("a log backup with the moment in it is in the store")
            with sql.connect(lab.RECOVERY.name, databases.TOOLBOX, timeout_s=1800) as session:
                session.run("EXEC bak.HoldDelayedCopy @DatabaseName = N'trade', @At = %s", (last_good,))
            story.tell("the delayed copy stands still one second before it")
            with sql.connect(lab.RECOVERY.name, "trade_delayed") as session:
                good = _prices(session)
            after = _bring_back(good)
            story.measure(
                "until every price was right again, s",
                story.tell("the prices are back, while everybody went on working"),
            )
        except LabError:
            # What was to be learned has been learned. The shops need not go on with these prices.
            _bring_back(before)
            raise
        finally:
            with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
                session.run("EXEC bak.ReleaseDelayedCopy @DatabaseName = N'trade'")
        if after != before:
            wrong = sum(after.get(key) != price for key, price in before.items())
            raise LabError(f"{wrong} prices are not what they were before")
    story.measure("prices", len(before))


def _prices(session: sql.Session) -> Prices:
    return {(row["item"], row["period"]): row["price"] for row in session.rows(PRICES)}


def _bring_back(good: Prices) -> Prices:
    """Returns all prices as they are afterwards."""
    rows = [{"item": item, "period": period, "price": price} for (item, period), price in good.items()]
    with sql.connect(lab.LISTENER.name, "trade") as session:
        for start in range(0, len(rows), BATCH):
            session.run(BRING_BACK, (json.dumps(rows[start : start + BATCH]),))
        return _prices(session)


def damaged_page(story: Story) -> None:
    """A disk returns something else than what was written to it"""
    primary = group.primary()
    with sales(story, outages=0):
        for role, server in (("a secondary", others(primary)[0]), ("the primary", primary)):
            _damage_one_page(story, server, role)


# The page with the oldest row of the largest table. It has long been on the disk. A page that somebody has just changed
# is still in memory only, and the damage would be overwritten before anybody saw it.
ONE_PAGE = """
SELECT TOP (1) P.file_id, P.page_id AS page, F.physical_name AS path
FROM dbo._AccumRg80
CROSS APPLY sys.fn_PhysLocCracker(%%physloc%%) AS P
INNER JOIN sys.database_files AS F ON F.file_id = P.file_id
ORDER BY _Period, _RecorderTRef, _RecorderRRef, _LineNo
"""
IN_MEMORY = """
SELECT COUNT(*) FROM sys.dm_os_buffer_descriptors
WHERE database_id = DB_ID() AND file_id = %s AND page_id = %s
"""
# 5 is "repaired". The view of the automatic repairs, sys.dm_hadr_auto_page_repair, is no proof: on a secondary it stays
# at "the answer has arrived" for good.
REPAIRED = """
SELECT COUNT(*) FROM msdb.dbo.suspect_pages
WHERE database_id = DB_ID(N'trade') AND page_id = %s AND event_type = 5 AND last_update_date >= %s
"""
# This was the drill and not the disk, and an alert would go on about it for a week.
FORGET = (
    "DELETE FROM msdb.dbo.suspect_pages WHERE database_id = DB_ID(N'trade') AND page_id = %s AND last_update_date >= %s"
)
READ_ALL = "SELECT COUNT_BIG(_Fld84) FROM dbo._AccumRg80 WITH (INDEX (1)) OPTION (MAXDOP 1)"


def _damage_one_page(story: Story, server: str, role: str) -> None:
    with sql.connect(server, "trade", timeout_s=600) as session:
        found = session.rows(ONE_PAGE)[0]
        session.run("DBCC DROPCLEANBUFFERS WITH NO_INFOMSGS")
        if session.value(IN_MEMORY, (found["file_id"], found["page"])):
            raise LabError("The page has changes that are not on the disk yet. Damaging it would prove nothing")
        began = session.value("SELECT SYSDATETIME()")
        where = f"of={shlex.quote(found['path'])} bs=8192 count=1 seek={found['page']}"
        shell.on_server(server, f"dd if=/dev/urandom {where} conv=notrunc oflag=direct status=none")
        story.restart_clock(f"page {found['page']} of trade on {server}, {role}, is not what was written there")
        errors = []
        while True:
            try:
                session.value(READ_ALL)
                break
            except sql.SqlError as error:
                errors.append(error.number)
                if len(errors) > 60:
                    raise
                time.sleep(0.5)
    if not errors:
        raise LabError("Nobody noticed the damaged page")
    after_s = story.tell(
        f"readers got error {', '.join(map(str, dict.fromkeys(errors)))}, then the page was whole again"
    )
    story.measure(f"until the page on {role} was whole again, s", after_s)
    with sql.connect(server) as session:
        if session.value(REPAIRED, (found["page"], began)) != 1:
            raise LabError(f"{server} does not say that it got the page from another replica")
        session.run(FORGET, (found["page"], began))
