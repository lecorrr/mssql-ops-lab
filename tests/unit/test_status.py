import pytest

from opslab import monitoring, status


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (0, "0 s"),
        (59.9, "59 s"),
        (60, "1 min"),
        (61, "1 min 1 s"),
        (3600, "1 h"),
        (3601, "1 h"),
        (93_600, "1 d 2 h"),
        (90_061, "1 d 1 h"),
    ],
)
def test_a_time_is_told_in_its_two_largest_units(seconds: float, text: str) -> None:
    assert status.span(seconds) == text


def test_two_alerts_of_one_server_can_be_told_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    """There were seven lines "DiskNearlyFull, server sql4", and none said which disk."""
    alerts = [
        ("DiskNearlyFull", "disk-full", {"severity": "critical", "folder": folder, "server": "sql4"})
        for folder in ("/sql/data", "/sql/log")
    ]
    monkeypatch.setattr(monitoring, "alerts_with_runbooks", lambda: alerts)
    assert status._alerts() == [
        ("DiskNearlyFull", "server sql4, folder /sql/data", "disk-full"),
        ("DiskNearlyFull", "server sql4, folder /sql/log", "disk-full"),
    ]
