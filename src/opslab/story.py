"""What happened in a drill and when, on one clock, and what was measured."""

import datetime as dt
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from opslab import console, lab, room

FOLDER = lab.MEASUREMENTS / "drills"
Measure = float | int

# What every drill measures. The pages are made from these.
SOLD = "sales confirmed"
LOST = "of them lost"
PAUSE = "nobody could sell for, s"


@dataclass
class Story:
    name: str
    title: str
    events: list[tuple[float, str]] = field(default_factory=list)
    measured: dict[str, Measure] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    _began: float = field(default_factory=time.monotonic)

    def tell(self, text: str) -> float:
        """Prints what happened with the seconds since the clock was started, and returns them."""
        after_s = round(time.monotonic() - self._began, 1)
        self.events.append((after_s, text))
        console.say(f"{after_s:8.1f} s  {text}")
        return after_s

    def note(self, text: str) -> None:
        """Something that is only known afterwards."""
        self.notes.append(text)
        console.say(f"            {text}")

    def restart_clock(self, text: str) -> None:
        """From here on everything counts from the moment when something broke."""
        self._began = time.monotonic()
        self.tell(text)

    def when(self, moment: float) -> float:
        """A moment of time.monotonic() on the story's clock."""
        return moment - self._began

    def measure(self, name: str, value: Measure) -> None:
        self.measured[name] = round(value, 1) if isinstance(value, float) else value


def save(stories: Sequence[Story], folder: Path = FOLDER) -> Path:
    """Of several runs, what happened in the middle one and what was measured in each. A single run can be lucky."""
    middle = sorted(stories, key=lambda story: story.measured[PAUSE])[len(stories) // 2]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{middle.name}.json"
    content = {
        "drill": middle.title,
        "day": dt.datetime.now(tz=dt.UTC).date().isoformat(),
        "computer": room.computer(),
        "events": [f"{after_s:.1f} s: {text}" for after_s, text in middle.events],
        "notes": middle.notes,
        "runs": [story.measured for story in stories],
    }
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
