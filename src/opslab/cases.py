"""Slow queries with their repair, and what each of them costs before and after.

All of it happens on the recovery server, in a copy of the trade system's database that comes out of the backups and is
thrown away at the end. Nobody who sells is slowed down by it, and nothing that a case changes stays.

The copy fits into memory, so the times are those of the processor alone. The number of pages is the better one to look
at: it is the same on every computer, and with a database that does not fit it is what the disk has to deliver.
"""

import datetime as dt
import json
import statistics
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from opslab import databases, lab, room, sql
from opslab.errors import LabError

COPY = "trade_cases"
RUNS = 5
# The platform keeps every date 2000 years ahead.
YEARS_AHEAD = 2000


@dataclass(frozen=True)
class Cost:
    ms: float
    pages: int | None = None


@dataclass
class Case:
    """What was compared, in the order in which it was measured."""

    name: str
    title: str
    costs: dict[str, Cost] = field(default_factory=dict)
    facts: dict[str, str] = field(default_factory=dict)

    def save(self) -> None:
        folder = lab.MEASUREMENTS / "cases"
        folder.mkdir(parents=True, exist_ok=True)
        content = {
            "case": self.title,
            "day": dt.datetime.now(tz=dt.UTC).date().isoformat(),
            "computer": room.computer(),
            "costs": {what: {"ms": cost.ms, "pages": cost.pages} for what, cost in self.costs.items()},
            "facts": self.facts,
        }
        text = json.dumps(content, indent=2, ensure_ascii=False) + "\n"
        (folder / f"{self.name}.json").write_text(text, encoding="utf-8")


def _cost(session: sql.Session, statement: str) -> Cost:
    """The time in the middle of several runs, after one that only brings the pages into memory."""

    def pages() -> int:
        return int(session.value("SELECT logical_reads FROM sys.dm_exec_sessions WHERE session_id = @@SPID"))

    session.rows(statement)
    times = []
    for _ in range(RUNS):
        before = pages()
        began = time.perf_counter()
        session.rows(statement)
        times.append((time.perf_counter() - began) * 1000)
        read = pages() - before
    return Cost(round(statistics.median(times), 1), read)


def missing_index(session: sql.Session, case: Case) -> None:
    """How did one item sell? The register is sorted by time, so all of it is read"""
    # One that sells now and then. Most items of a shop are like that.
    item = session.value(
        "SELECT TOP (1) _Fld82RRef FROM dbo._AccumRg80 GROUP BY _Fld82RRef HAVING COUNT(*) < 100"
        " ORDER BY COUNT(*) DESC, _Fld82RRef"
    )
    ask = f"""
        SELECT YEAR(_Period) AS Year, MONTH(_Period) AS Month, SUM(_Fld83) AS Pieces, SUM(_Fld84) AS Amount
        FROM dbo._AccumRg80 WHERE _Fld82RRef = 0x{item.hex()} GROUP BY YEAR(_Period), MONTH(_Period)"""
    case.costs["without the index"] = _cost(session, ask)
    # What the platform makes when somebody ticks "index" at a dimension of the register.
    index = "_AccumRg80_ByDims82_RTRN"
    began = time.perf_counter()
    session.run(f"CREATE INDEX {index} ON dbo._AccumRg80 (_Fld82RRef, _Period, _RecorderTRef, _RecorderRRef, _LineNo)")
    case.facts["making the index took"] = f"{time.perf_counter() - began:.1f} s"
    case.costs["with it"] = _cost(session, ask)
    size = (
        "SELECT SUM(used_page_count) / 128 FROM sys.dm_db_partition_stats AS S INNER JOIN sys.indexes AS I"
        f" ON I.object_id = S.object_id AND I.index_id = S.index_id WHERE I.name = '{index}'"
    )
    case.facts["it needs"] = f"{session.value(size)} MB, and every sale has to be written into it too"


def function_on_column(session: sql.Session, case: Case) -> None:
    """The sales of one day. Whoever takes the platform's 2000 years off each date first has no index any more"""
    # An ordinary day from the made-up history. On the last one the drills may have sold a lot.
    first = session.value("SELECT MIN(_Period) FROM dbo._AccumRg80")
    day = dt.date(first.year - YEARS_AHEAD, first.month, first.day) + dt.timedelta(days=20)
    ask = "SELECT COUNT(*) AS Lines, SUM(_Fld84) AS Amount FROM dbo._AccumRg80 WHERE {0} >= {1} AND {0} < {2}"
    dates = [f"CONVERT(datetime2(0), '{each:%Y%m%d}')" for each in (day, day + dt.timedelta(days=1))]
    case.costs["the years are taken off every date in the table"] = _cost(
        session, ask.format(f"DATEADD(YEAR, -{YEARS_AHEAD}, _Period)", *dates)
    )
    case.costs["they are added once, to the date that is asked for"] = _cost(
        session, ask.format("_Period", *(f"DATEADD(YEAR, {YEARS_AHEAD}, {date})" for date in dates))
    )


CASES: dict[str, Callable[[sql.Session, Case], None]] = {
    "missing-index": missing_index,
    "function-on-column": function_on_column,
}


def title(name: str) -> str:
    return (CASES[name].__doc__ or name).splitlines()[0]


@contextmanager
def _another_session() -> Iterator[sql.Session]:
    with sql.connect(lab.RECOVERY.name, COPY, timeout_s=600) as session:
        yield session


def run(names: list[str]) -> Iterator[Case]:
    if unknown := [name for name in names if name not in CASES]:
        raise LabError(f"There is no case called '{unknown[0]}'. There are: {', '.join(CASES)}")
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX, timeout_s=3600) as toolbox:
        toolbox.run("IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = %s) EXEC bak.DropCopy %s", (COPY, COPY))
        toolbox.run("EXEC bak.RestoreCopy @DatabaseName = N'trade', @CopyName = %s", (COPY,))
        try:
            for name in names:
                case = Case(name, title(name))
                with _another_session() as session:
                    CASES[name](session, case)
                case.save()
                yield case
        finally:
            toolbox.run("EXEC bak.DropCopy %s", (COPY,))
