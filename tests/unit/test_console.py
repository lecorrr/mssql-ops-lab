"""What people see."""

import pytest

from opslab import console


def test_a_row_of_a_table_is_one_line_whatever_is_in_it(capsys: pytest.CaptureFixture[str]) -> None:
    rows = [(1, "SELECT *\r\n    FROM dbo.Sale\n"), (22, None), (3, "  below the one that blocks it")]
    console.table(("n", "statement"), rows)
    assert capsys.readouterr().out.splitlines() == [
        "n   statement",
        "--  ------------------------------",
        "1   SELECT * FROM dbo.Sale",
        "22",
        "3     below the one that blocks it",
    ]


def test_a_long_text_is_shown_whole_and_not_underlined_whole(capsys: pytest.CaptureFixture[str]) -> None:
    reason = "The operating system returned an error. " * 20
    console.table(("time", "message", "job"), [("19:01", reason, "restore drill")])
    header, rule, row = capsys.readouterr().out.splitlines()
    assert reason in row
    assert rule.split() == ["-" * 5, "-" * console.LONGEST_RULE, "-" * 13]
    assert rule.index("-" * 13, 100) == header.index("job") == row.index("restore drill")
