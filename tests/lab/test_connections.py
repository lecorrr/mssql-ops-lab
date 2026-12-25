"""The connection to SQL Server that everything else here is built on."""

from collections.abc import Iterator

import pytest

from opslab import lab, sql
from opslab.errors import LabError


@pytest.fixture(scope="module")
def session() -> Iterator[sql.Session]:
    with sql.connect(lab.RECOVERY.name) as opened:
        yield opened


def test_a_statement_without_parameters_goes_out_as_it_is(session: sql.Session) -> None:
    # The driver takes None for one parameter, and writes NULL wherever a text says %s.
    assert session.value("SELECT 'a %s c' AS text") == "a %s c"
    assert session.value("SELECT FORMATMESSAGE('%s of %d', 'one', 2) AS text") == "one of 2"


def test_values_go_out_as_parameters(session: sql.Session) -> None:
    text = "it's 100 % ? %s"
    row = session.rows("SELECT %s AS text, %s AS number, %s AS nothing", (text, 5, None))[0]
    assert row == {"text": text, "number": 5, "nothing": None}


def test_ukrainian_text_survives_both_ways(session: sql.Session) -> None:
    assert session.value("SELECT %s AS text", ("Їжак, ґанок і є",)) == "Їжак, ґанок і є"


def test_an_error_carries_its_number(session: sql.Session) -> None:
    with pytest.raises(sql.SqlError, match="Divide by zero") as error:
        session.run("SELECT 1 / 0 AS nothing")
    assert error.value.number == 8134


def test_messages_of_the_server_are_kept(session: sql.Session) -> None:
    session.run("PRINT N'changed: щось'")
    assert session.messages[-1] == "changed: щось"


def test_value_wants_exactly_one_row(session: sql.Session) -> None:
    with pytest.raises(LabError, match="Expected one row and got 0"):
        session.value("SELECT 1 AS one WHERE 1 = 0")
