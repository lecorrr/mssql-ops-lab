"""Writes what was measured into the documentation, so that no number there is typed by hand.

A page says where a table belongs with a comment that nobody sees, `<!-- measured: case sniffing -->`, and everything
from there to `<!-- end -->` is made from the files under measurements/. After a drill or a case: `make generate`.
"""

import json
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from opslab import lab
from opslab.errors import LabError
from opslab.story import LOST, PAUSE, SOLD

BLOCK = re.compile(r"(<!-- measured: (?P<what>[a-z-]+)(?: (?P<name>[a-z-]+))? -->\n).*?(<!-- end -->)", re.DOTALL)
Saved = dict[str, Any]


def _read(path: Path) -> Saved:
    if not path.is_file():
        raise LabError(f"{path.relative_to(lab.ROOT)} is missing. It is written when that is measured")
    content = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(content, dict):
        raise LabError(f"{path.relative_to(lab.ROOT)} is not what a measurement writes")
    return content


def _table(header: Iterable[str], rows: Iterable[Iterable[str]]) -> str:
    lines = [list(header), *(list(row) for row in rows)]
    lines.insert(1, ["---"] * len(lines[0]))
    return "\n".join(f"| {' | '.join(cells)} |" for cells in lines)


def _measured_on(saved: Saved) -> str:
    return f"Measured on {saved['day']} with {saved['computer']}."


def _all_measured_on(everything: dict[str, Saved]) -> str:
    """One sentence for all of them, or one for each day and computer if somebody has repeated only some."""
    names_at: dict[str, list[str]] = {}
    for name, saved in everything.items():
        names_at.setdefault(_measured_on(saved), []).append(f"`{name}`")
    if len(names_at) == 1:
        return next(iter(names_at))
    return "\n".join(f"- {', '.join(names)}: {where}" for where, names in names_at.items())


def _seconds(value: float) -> str:
    return f"{value:.1f} s" if value < 10 else f"{value:,.0f} s"


def _milliseconds(value: float) -> str:
    return f"{value:.1f} ms" if value < 10 else f"{value:,.0f} ms"


def _case(name: str) -> str:
    saved = _read(lab.MEASUREMENTS / "cases" / f"{name}.json")
    with_pages = any(cost["pages"] for cost in saved["costs"].values())
    header = ("", "Time", "Pages read") if with_pages else ("", "Time")
    rows = [
        (what, _milliseconds(cost["ms"]), *([f"{cost['pages']:,}"] if with_pages else []))
        for what, cost in saved["costs"].items()
    ]
    facts = [f"- {what} {value}" for what, value in saved["facts"].items()]
    return "\n\n".join(filter(None, (_table(header, rows), "\n".join(facts), _measured_on(saved))))


def _pause(runs: Sequence[Saved]) -> str:
    """The middle one of several runs, and how far the others were from it."""
    lengths = sorted(run[PAUSE] for run in runs)
    middle = lengths[len(lengths) // 2]
    text = _seconds(middle) if middle else "not at all"
    if lengths[0] == lengths[-1]:
        return text
    return f"{text} ({_seconds(lengths[0])} to {_seconds(lengths[-1])} in {len(lengths)} runs)"


def _drills(_: str) -> str:
    """One line for each, in the order in which the program lists them."""
    # The drills use half of the package, and only this table needs their order.
    from opslab import drills  # noqa: PLC0415

    everything = {name: _read(lab.MEASUREMENTS / "drills" / f"{name}.json") for name in drills.DRILLS}
    rows = []
    for name, saved in everything.items():
        lost, sold = (sum(run[what] for run in saved["runs"]) for what in (LOST, SOLD))
        rows.append((f"`{name}`", saved["drill"], _pause(saved["runs"]), f"{lost:,} of {sold:,}"))
    header = ("Drill", "What happens", "Nobody could sell", "Confirmed sales lost")
    return f"{_table(header, rows)}\n\n{_all_measured_on(everything)}"


def _drill(name: str) -> str:
    saved = _read(lab.MEASUREMENTS / "drills" / f"{name}.json")
    rows = [event.split(": ", 1) for event in saved["events"]]
    which = f" The middle one of {len(saved['runs'])} runs." if len(saved["runs"]) > 1 else ""
    return _table(("After", "What happened"), rows) + f"\n\n{_measured_on(saved)}{which}"


def _big(_: str) -> str:
    saved = _read(lab.MEASUREMENTS / "big.json")
    rows = [
        (
            each["task"],
            f"{each['usual']}: {_seconds(each['usual_s'])}",
            f"{each['better']}: {_seconds(each['better_s'])}",
        )
        for each in saved["compared"]
    ]
    notes = [f"- {each['task']}: {each['note']}" for each in saved["compared"] if each["note"]]
    size = (
        f"{saved['rows']:,} rows, {saved['database, GiB']:.0f} GiB, on an instance with "
        f"{saved['memory of the instance, GiB']:.0f} GiB of memory. {_measured_on(saved)}"
    )
    return "\n\n".join(
        filter(None, (_table(("Task", "The usual way", "The way for a large database"), rows), "\n".join(notes), size))
    )


TABLES: dict[str, Callable[[str], str]] = {"case": _case, "drills": _drills, "drill": _drill, "big": _big}


def filled(text: str) -> str:
    """The same page with every table made anew."""

    def fill(block: re.Match[str]) -> str:
        what = block["what"]
        if what not in TABLES:
            raise LabError(f"There is no table '{what}'. There are: {', '.join(TABLES)}")
        return f"{block[1]}{TABLES[what](block['name'] or '')}\n{block[4]}"

    return BLOCK.sub(fill, text)


def pages() -> list[Path]:
    """All pages with a table in them."""
    return [
        path
        for path in sorted((*lab.ROOT.glob("*.md"), *lab.ROOT.glob("docs/**/*.md")))
        if BLOCK.search(path.read_text(encoding="utf-8"))
    ]


def write_all() -> list[str]:
    """Returns the pages that have changed."""
    changed = []
    for path in pages():
        text = path.read_text(encoding="utf-8")
        if (new := filled(text)) != text:
            path.write_text(new, encoding="utf-8")
            changed.append(str(path.relative_to(lab.ROOT)))
    return changed
