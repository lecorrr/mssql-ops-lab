"""What is kept of a drill, and what the pages make of it."""

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from opslab import drills, lab, measurements
from opslab.story import LOST, PAUSE, SOLD, Story, save


def told(name: str, *, pause_s: float, sold: int = 100, lost: int = 0) -> Story:
    story = Story(name, f"What {name} does")
    story.events.append((pause_s, f"over after {pause_s}"))
    for what, value in ((SOLD, sold), (LOST, lost), (PAUSE, pause_s)):
        story.measure(what, value)
    return story


def page_after(folder: Path, monkeypatch: pytest.MonkeyPatch, runs: Sequence[Story]) -> str:
    """What is in the documentation when every drill was run, one of them several times."""
    for name in drills.DRILLS:
        save([told(name, pause_s=0)], folder / "drills")
    save(runs, folder / "drills")
    monkeypatch.setattr(lab, "MEASUREMENTS", folder)
    return measurements.filled("<!-- measured: drills -->\n<!-- end -->")


def table_of_drills(folder: Path, monkeypatch: pytest.MonkeyPatch, runs: Sequence[Story]) -> str:
    page = page_after(folder, monkeypatch, runs)
    return next(line for line in page.splitlines() if line.startswith(f"| `{runs[0].name}`"))


def test_the_story_that_is_kept_is_neither_the_lucky_run_nor_the_unlucky_one(tmp_path: Path) -> None:
    runs = [told("power-cut", pause_s=pause_s) for pause_s in (62.1, 40.9, 47.0, 44.4, 45.5)]
    kept = json.loads(save(runs, tmp_path).read_text(encoding="utf-8"))
    assert kept["events"] == ["45.5 s: over after 45.5"]
    assert [run[PAUSE] for run in kept["runs"]] == [62.1, 40.9, 47.0, 44.4, 45.5]


def test_what_is_kept_can_be_read_by_people(tmp_path: Path) -> None:
    story = told("power-cut", pause_s=41.4499)
    story.note("ціна знову правильна")
    text = save([story], tmp_path / "new" / "folder").read_text(encoding="utf-8")
    assert "ціна знову правильна" in json.loads(text)["notes"]
    assert '\n  "notes": [\n    "ціна знову правильна"\n  ]' in text
    assert f'"{PAUSE}": 41.4' in text
    assert f'"{SOLD}": 100,' in text


def test_the_page_says_how_far_apart_the_runs_were(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs = [
        told("power-cut", pause_s=pause_s, sold=1000, lost=lost) for pause_s, lost in ((62.1, 0), (9.94, 2), (44.4, 1))
    ]
    line = table_of_drills(tmp_path, monkeypatch, runs)
    assert line == "| `power-cut` | What power-cut does | 44 s (9.9 s to 62 s in 3 runs) | 3 of 3,000 |"


def test_the_page_says_nothing_about_runs_when_there_was_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line = table_of_drills(tmp_path, monkeypatch, [told("bad-update", pause_s=0, sold=77)])
    assert line == "| `bad-update` | What bad-update does | not at all | 0 of 77 |"


def test_the_page_says_once_where_everything_was_measured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = page_after(tmp_path, monkeypatch, [told("cut-off", pause_s=1)])
    assert page.count("easured on ") == 1


def test_a_drill_that_was_repeated_elsewhere_does_not_speak_for_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page_after(tmp_path, monkeypatch, [told("cut-off", pause_s=1)])
    repeated = tmp_path / "drills" / "damaged-page.json"
    saved = json.loads(repeated.read_text(encoding="utf-8")) | {"day": "2031-05-04", "computer": "an abacus"}
    repeated.write_text(json.dumps(saved), encoding="utf-8")
    page = measurements.filled("<!-- measured: drills -->\n<!-- end -->")
    about_it = [line for line in page.splitlines() if "abacus" in line]
    assert about_it == ["- `damaged-page`: Measured on 2031-05-04 with an abacus."]
    about_the_others = [line for line in page.splitlines() if "easured on" in line and "abacus" not in line]
    assert len(about_the_others) == 1
    assert "`power-cut`, " in about_the_others[0]
