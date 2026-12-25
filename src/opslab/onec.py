"""What the numbers in the trade system's tables stand for, and how 1C:Enterprise writes that down.

A 1C database names its tables _Document40 and its columns _Fld43. The list that says what belongs to what is in the
database itself: Params has a file called DBNames with every number and its UUID, and Config has a file for each object
with its name in it. Both are compressed. This module makes those files for the lab, and onec.ShowObjects in the dba
database reads them, the way it would in a real one.

The layout follows what the open DaJet project reads (https://github.com/zhichkin/dajet-metadata). The files made here
have what is needed to find a name. They are not a configuration that a 1C server would load.
"""

import uuid
import zlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from opslab import sql

NAMESPACE = uuid.UUID("5f0c1c0a-8a3b-4c55-9d1e-6d5b0f2f7a10")
NOTHING = uuid.UUID(int=0)


@dataclass(frozen=True)
class Part:
    """The lines of a document."""

    number: int
    name: str
    line_number: int
    fields: Mapping[int, str]


@dataclass(frozen=True)
class Object:
    kind: str
    number: int
    name: str
    fields: Mapping[int, str] = field(default_factory=dict)
    part: Part | None = None
    # A register's totals: the kind and the number of their table.
    totals: tuple[str, int] | None = None

    @property
    def table(self) -> str:
        return f"_{self.kind}{self.number}"


LINES = "Товари"
ITEM, QUANTITY, PRICE, TOTAL, PLACE, COUNTERPARTY = "Номенклатура", "Кількість", "Ціна", "Сума", "Склад", "Контрагент"

CONFIGURATION = (
    Object("Reference", 10, "Номенклатура", {11: "Артикул"}),
    Object("Reference", 20, "Контрагенти", {21: "КодЄДРПОУ"}),
    Object("Reference", 25, "Склади", {26: "ВидСкладу"}),
    Object("Enum", 27, "ВидиСкладів"),
    Object(
        "Document", 40, "ПродажТоварів", {41: PLACE, 42: COUNTERPARTY, 43: TOTAL},
        part=Part(44, LINES, 45, {46: ITEM, 47: QUANTITY, 48: PRICE, 49: TOTAL}),
    ),
    Object(
        "Document", 50, "НадходженняТоварів", {51: PLACE, 52: COUNTERPARTY, 53: TOTAL},
        part=Part(54, LINES, 55, {56: ITEM, 57: QUANTITY, 58: PRICE, 59: TOTAL}),
    ),
    Object(
        "Document", 60, "ПереміщенняТоварів", {61: "СкладВідправник", 62: "СкладОтримувач"},
        part=Part(64, LINES, 65, {66: ITEM, 67: QUANTITY}),
    ),
    Object("AccumRg", 70, "ТовариНаСкладах", {71: PLACE, 72: ITEM, 73: QUANTITY}, totals=("AccumRgT", 74)),
    Object("AccumRg", 80, "Продажі", {81: PLACE, 82: ITEM, 83: QUANTITY, 84: TOTAL}, totals=("AccumRgTn", 85)),
    Object("InfoRg", 90, "ЦіниНоменклатури", {91: ITEM, 92: PRICE}),
)  # fmt: skip


def uuid_of(kind: str, number: int) -> uuid.UUID:
    """The same on every computer, so that two installations can be compared."""
    return uuid.uuid5(NAMESPACE, f"{kind}{number}")


def database_names() -> Iterator[tuple[uuid.UUID, str, int]]:
    """UUID, kind and number of everything that has a number. Totals have the UUID of their register."""
    for thing in CONFIGURATION:
        owner = uuid_of(thing.kind, thing.number)
        yield owner, thing.kind, thing.number
        for number in thing.fields:
            yield uuid_of("Fld", number), "Fld", number
        if thing.part:
            lines = uuid_of("VT", thing.part.number)
            yield lines, "VT", thing.part.number
            yield lines, "LineNo", thing.part.line_number
            for number in thing.part.fields:
                yield uuid_of("Fld", number), "Fld", number
        if thing.totals:
            yield owner, *thing.totals


def database_names_file() -> str:
    entries = [f'{{{identity},"{kind}",{number}}}' for identity, kind, number in database_names()]
    return f"{{1,\n{{{len(entries)},\n" + ",\n".join(entries) + "\n}\n}"


def _head(identity: uuid.UUID, name: str) -> str:
    """Where a name is: right after the UUID of whatever has it."""
    return f'{{3,\n{{1,0,{identity}}},"{name}",\n{{1,"uk","{name}"}},"",0,0,{NOTHING},0}}'


def configuration_file(thing: Object) -> str:
    def fields(numbers: Mapping[int, str]) -> str:
        each = [f"{{\n{{0,\n{_head(uuid_of('Fld', number), name)}\n}},0}}" for number, name in numbers.items()]
        return f"{{{len(each)}," + ",".join(each) + "}"

    pieces = [f"{{0,\n{_head(uuid_of(thing.kind, thing.number), thing.name)}\n}}", fields(thing.fields)]
    if thing.part:
        lines = _head(uuid_of("VT", thing.part.number), thing.part.name)
        pieces.append(f"{{1,\n{{0,\n{lines}\n}},{fields(thing.part.fields)}}}")
    return "{1,\n{" + ",\n".join(pieces) + "\n},0}"


def pack(text: str) -> bytes:
    """UTF-8 with its mark at the beginning, deflated, without the header that gzip or zlib would add."""
    squeeze = zlib.compressobj(level=9, wbits=-zlib.MAX_WBITS)
    return squeeze.compress(text.encode("utf-8-sig")) + squeeze.flush()


def write(session: sql.Session) -> None:
    """Puts the files into the trade system's database."""
    configuration = {str(uuid_of(thing.kind, thing.number)): configuration_file(thing) for thing in CONFIGURATION}
    for table, files in (("Params", {"DBNames": database_names_file()}), ("Config", configuration)):
        session.run(f"DELETE FROM dbo.{table}")
        for name, text in files.items():
            packed = pack(text)
            session.run(
                f"INSERT INTO dbo.{table} (FileName, Creation, Modified, Attributes, DataSize, BinaryData, PartNo)"
                " VALUES (%s, SYSDATETIME(), SYSDATETIME(), 0, %s, %s, 0)",
                (name, len(packed), packed),
            )
