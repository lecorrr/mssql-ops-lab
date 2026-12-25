"""The names that people know have to lead to the tables that are really there."""

import re
import zlib

from opslab import lab, onec

SCHEMA = (lab.ROOT / "db/trade/migrations/V001__tables_of_the_platform.sql").read_text(encoding="utf-8")
TABLES = {
    match[1]: set(re.findall(r"^\s+(_\w+)\s", match[2], re.MULTILINE))
    for match in re.finditer(r"CREATE TABLE dbo\.(\w+)\s*\((.*?)^\)", SCHEMA, re.DOTALL | re.MULTILINE)
}


def column(number: int, table: str) -> bool:
    """A field that points to something ends in RRef, and any other has nothing behind its number."""
    return bool({f"_Fld{number}", f"_Fld{number}RRef"} & TABLES[table])


def test_every_object_has_its_table_and_every_field_its_column() -> None:
    for thing in onec.CONFIGURATION:
        assert [number for number in thing.fields if not column(number, thing.table)] == [], thing.name
        if thing.part:
            lines = f"{thing.table}_VT{thing.part.number}"
            assert f"_LineNo{thing.part.line_number}" in TABLES[lines]
            assert [number for number in thing.part.fields if not column(number, lines)] == [], lines
        if thing.totals:
            kind, number = thing.totals
            assert f"_{kind}{number}" in TABLES


def test_every_table_belongs_to_an_object() -> None:
    known = {"_YearOffset", "Params", "Config"}
    for thing in onec.CONFIGURATION:
        known.add(thing.table)
        if thing.part:
            known.add(f"{thing.table}_VT{thing.part.number}")
        if thing.totals:
            known.add(f"_{thing.totals[0]}{thing.totals[1]}")
    assert known == set(re.findall(r"CREATE TABLE dbo\.(\w+)", SCHEMA))


def test_no_number_is_used_twice() -> None:
    numbers = [number for _, kind, number in onec.database_names() if kind != "LineNo"]
    assert len(numbers) == len(set(numbers))


def test_the_list_of_names_says_how_long_it_is() -> None:
    text = onec.database_names_file()
    entries = re.findall(r'\{([0-9a-f-]{36}),"(\w+)",(\d+)\}', text)
    assert text.startswith(f"{{1,\n{{{len(entries)},\n")
    assert [(kind, int(number)) for _, kind, number in entries] == [
        (kind, number) for _, kind, number in onec.database_names()
    ]


def test_every_number_in_the_list_leads_to_a_name_in_a_file() -> None:
    """The UUID is all that the list and the files have in common."""
    files = "".join(onec.configuration_file(thing) for thing in onec.CONFIGURATION)
    names = list(onec.database_names())
    assert [(kind, number) for identity, kind, number in names if f'{{1,0,{identity}}},"' not in files] == []
    of_objects = {kind for thing in onec.CONFIGURATION for kind in (thing.kind, *(thing.totals or ())[:1])}
    assert {kind for _, kind, _ in names} - of_objects == {"Fld", "VT", "LineNo"}


def test_a_name_comes_right_after_the_uuid_of_what_has_it() -> None:
    sale = next(thing for thing in onec.CONFIGURATION if thing.name == "ПродажТоварів")
    text = onec.configuration_file(sale)
    for kind, number, name in (
        ("Document", 40, "ПродажТоварів"),
        ("Fld", 43, "Сума"),
        ("VT", 44, "Товари"),
        ("Fld", 47, "Кількість"),
    ):
        assert f'{onec.uuid_of(kind, number)}}},"{name}"' in text


def test_a_file_is_utf_8_with_its_mark_and_deflated_without_a_header() -> None:
    packed = onec.pack("Склад")
    assert zlib.decompress(packed, wbits=-zlib.MAX_WBITS) == b"\xef\xbb\xbf" + "Склад".encode()
