"""Whoever waits for a copy that nobody makes any more would wait for hours, so the waiting ends with the reason."""

import re
from collections.abc import Sequence
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from opslab import group, sql
from opslab.errors import LabError

Answer = dict[str, int] | None
HAS_IT: Answer = {"has_it": 1, "is_getting_it": 0}
IS_GETTING_IT: Answer = {"has_it": 0, "is_getting_it": 1}
KNOWS_NOTHING: Answer = {"has_it": 0, "is_getting_it": 0}
SAYS_NOTHING: Answer = None


def _a_copy(monkeypatch: pytest.MonkeyPatch, state: str, answers: Sequence[Answer]) -> list[Answer]:
    """What the primary says about a copy of `trade` that has not arrived on sql2, and then what sql2 says.

    Returns those of its answers that nobody has asked for yet.
    """
    left = list(answers)
    copy = {"replica": "sql2", "name": "trade", "state": state, "reason": "Seeding" if state == "FAILED" else None}

    def connect(server: str, **_: object) -> object:
        answer = left.pop(0) if server == "sql2" else copy
        if answer is SAYS_NOTHING:
            raise sql.SqlError(20009, "nobody answers")

        def rows(statement: str, parameters: Sequence[object]) -> list[object]:
            assert len(re.findall("%[sd]", statement)) == len(parameters)
            return [answer]

        return nullcontext(SimpleNamespace(rows=rows))

    monkeypatch.setattr(sql, "connect", connect)
    monkeypatch.setattr("time.sleep", lambda _: None)
    return left


@pytest.mark.parametrize(
    ("state", "answers", "reason"),
    [
        ("FAILED", [KNOWS_NOTHING, KNOWS_NOTHING], "Seeding"),
        ("FAILED", [IS_GETTING_IT, IS_GETTING_IT], "Seeding"),  # it remembers an earlier copy that has arrived
        ("SEEDING", [KNOWS_NOTHING, KNOWS_NOTHING], "cut off by a restart"),
        ("CATCHUP", [KNOWS_NOTHING, KNOWS_NOTHING], "cut off by a restart"),
    ],
)
def test_a_copy_that_nobody_makes_any_more_ends_the_waiting(
    monkeypatch: pytest.MonkeyPatch, state: str, answers: Sequence[Answer], reason: str
) -> None:
    _a_copy(monkeypatch, state, answers)
    with pytest.raises(LabError, match=rf"given up on copying trade on sql2 \({reason}\).*{group.RUNBOOK}"):
        group.expect_copies_to_come({("sql2", "trade")})


@pytest.mark.parametrize(
    ("state", "answers"),
    [
        ("SEEDING", [IS_GETTING_IT]),
        ("SEEDING", [KNOWS_NOTHING, IS_GETTING_IT]),  # it has begun this very moment
        ("SEEDING", [SAYS_NOTHING]),  # it is starting, and nobody can say it yet
        ("FAILED", [HAS_IT]),  # it is only behind, and the primary has asked too early
        ("FAILED", [SAYS_NOTHING]),
    ],
)
def test_a_copy_that_is_there_or_may_be_on_its_way_is_waited_for(
    monkeypatch: pytest.MonkeyPatch, state: str, answers: Sequence[Answer]
) -> None:
    left = _a_copy(monkeypatch, state, answers)
    group.expect_copies_to_come({("sql2", "trade")})
    assert left == []


def test_a_lost_copy_that_nobody_waits_for_disturbs_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    _a_copy(monkeypatch, "FAILED", [KNOWS_NOTHING, KNOWS_NOTHING])
    group.expect_copies_to_come({("sql3", "trade")})
