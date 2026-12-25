"""What a report about sales says about an outage."""

import pytest

from opslab.cashiers import Report, Sale


def report(*confirmed_at: float, took_s: float = 0.01) -> Report:
    return Report(seconds=100, sales=[Sale(b"", moment, took_s) for moment in confirmed_at])


def test_a_pause_begins_with_the_last_confirmation_before_it() -> None:
    """Several cashiers report in any order."""
    pauses = report(12.0, 1.0, 1.5, 41.0, 12.2).pauses(longer_than_s=5)
    assert [began for began, _ in pauses] == [1.5, 12.2]
    assert [length_s for _, length_s in pauses] == pytest.approx([10.5, 28.8])


def test_the_longest_pause() -> None:
    assert report(0.0, 1.0, 38.0, 39.0).longest_pause_s == pytest.approx(37.0)


def test_without_sales_the_pause_is_the_whole_time() -> None:
    assert report().longest_pause_s == 100
    assert report(5.0).longest_pause_s == 100


def test_the_time_that_most_sales_stayed_under() -> None:
    slow_ones = Report(100, [Sale(b"", 0, number / 1000) for number in range(1, 101)])
    assert slow_ones.took_ms(0.5) == pytest.approx(51)
    assert slow_ones.took_ms(0.99) == pytest.approx(100)
    assert slow_ones.took_ms(1) == pytest.approx(100)
    assert report().took_ms(0.99) == 0.0


def test_empty_shelves_are_said() -> None:
    """Fewer sales than were asked for looked like a slow server, and the shops had simply sold out."""
    full, empty = report(1.0, 2.0), report(1.0, 2.0)
    empty.refused = 206
    assert "shelf" not in str(full)
    assert "206 customers left because the shelf was empty" in str(empty)
