"""Cashiers who sell through the listener, the way the trade system's own server would.

Each sale is one transaction over six tables, and each cashier remembers what was confirmed. After an outage that list
is compared with the database, which is the only proof that nothing was lost.

A connection can break after the COMMIT was sent and before the answer came. Then nobody knows whether there was a
sale. The cashier asks again with the same document's UUID, and the database says whether it has it already.
"""

import itertools
import json
import random
import threading
import time
import uuid
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from opslab import lab, sql
from opslab.errors import LabError

DATABASE = "trade"
USER = "onec_server"
PROGRAM = "1C cashier"
# How long a cashier waits for a new connection, and for an answer, before trying again.
LOGIN_TIMEOUT_S = 3
ANSWER_TIMEOUT_S = 10
PAUSE_BEFORE_RETRY_S = 0.25
# After the order to stop. Longer than any failover should take.
GIVE_UP_AFTER_S = 90

# Parameters, and not values in the text, so that SQL Server keeps one plan for all sales.
SELL = """
EXEC sys.sp_executesql N'
SET NOCOUNT, XACT_ABORT ON;
IF EXISTS (SELECT 1 FROM dbo._Document40 WHERE _IDRRef = @Id)
BEGIN
    SELECT ''was there'' AS Answer;
    RETURN;
END;

DECLARE @Now datetime2(0) = DATEADD(YEAR, 2000, SYSUTCDATETIME()), @Lines int, @Changed int;
DECLARE @Month datetime2(0) = DATEFROMPARTS(YEAR(@Now), MONTH(@Now), 1);
DECLARE @Line TABLE (
    LineNumber int NOT NULL, Item binary(16) NOT NULL PRIMARY KEY, Quantity int NOT NULL, Price numeric(15, 2) NOT NULL
);
INSERT INTO @Line (LineNumber, Item, Quantity, Price)
SELECT LineNumber, CONVERT(binary(16), Item, 2), Quantity, Price
FROM OPENJSON(@Basket) WITH (LineNumber int, Item char(32), Quantity int, Price numeric(15, 2));
SET @Lines = @@ROWCOUNT;

BEGIN TRANSACTION;
UPDATE T SET _Fld73 = T._Fld73 - L.Quantity
FROM dbo._AccumRgT74 AS T
INNER JOIN @Line AS L ON L.Item = T._Fld72RRef
WHERE T._Period = ''59991101'' AND T._Fld71RRef = @Place AND T._Splitter = 0 AND T._Fld73 >= L.Quantity;
IF @@ROWCOUNT < @Lines
BEGIN
    ROLLBACK TRANSACTION;
    SELECT ''not enough'' AS Answer;
    RETURN;
END;

INSERT INTO dbo._Document40
    (_IDRRef, _Marked, _Date_Time, _NumberPrefix, _Number, _Posted, _Fld41RRef, _Fld42RRef, _Fld43)
SELECT @Id, 0x00, @Now, DATEFROMPARTS(YEAR(@Now), 1, 1), @Number, 0x01, @Place, @Party, SUM(Quantity * Price)
FROM @Line;
INSERT INTO dbo._Document40_VT44 (_Document40_IDRRef, _KeyField, _LineNo45, _Fld46RRef, _Fld47, _Fld48, _Fld49)
SELECT @Id, CONVERT(binary(4), LineNumber), LineNumber, Item, Quantity, Price, Quantity * Price FROM @Line;
INSERT INTO dbo._AccumRg70
    (_Period, _RecorderTRef, _RecorderRRef, _LineNo, _Active, _RecordKind, _Fld71RRef, _Fld72RRef, _Fld73)
SELECT @Now, 0x00000028, @Id, LineNumber, 0x01, 1, @Place, Item, Quantity FROM @Line;
INSERT INTO dbo._AccumRg80
    (_Period, _RecorderTRef, _RecorderRRef, _LineNo, _Active, _Fld81RRef, _Fld82RRef, _Fld83, _Fld84)
SELECT @Now, 0x00000028, @Id, LineNumber, 0x01, @Place, Item, Quantity, Quantity * Price FROM @Line;
MERGE INTO dbo._AccumRgTn85 WITH (HOLDLOCK) AS T
USING @Line AS L ON T._Period = @Month AND T._Fld81RRef = @Place AND T._Fld82RRef = L.Item AND T._Splitter = 0
WHEN MATCHED THEN UPDATE SET _Fld83 = T._Fld83 + L.Quantity, _Fld84 = T._Fld84 + L.Quantity * L.Price
WHEN NOT MATCHED THEN INSERT (_Period, _Fld81RRef, _Fld82RRef, _Fld83, _Fld84, _Splitter)
    VALUES (@Month, @Place, L.Item, L.Quantity, L.Quantity * L.Price, 0);
COMMIT TRANSACTION;
SELECT ''sold'' AS Answer;',
    N'@Id binary(16), @Number nchar(11), @Place binary(16), @Party binary(16), @Basket nvarchar(max)',
    @Id = %s, @Number = %s, @Place = %s, @Party = %s, @Basket = %s
"""

# The shops with the most to sell come first. Always the same ones would be sold out after an hour of drills.
SHOPS = """
SELECT P._IDRRef AS place FROM dbo._Reference25 AS P
INNER JOIN dbo._Enum27 AS K ON K._IDRRef = P._Fld26RRef AND K._EnumOrder = 0
CROSS APPLY
(
    SELECT COUNT(*) AS items FROM dbo._AccumRgT74 AS T
    WHERE T._Period = '59991101' AND T._Fld71RRef = P._IDRRef AND T._Fld73 >= 10
) AS S
WHERE S.items > 0
ORDER BY S.items DESC, P._Code
"""

SHELF = """
SELECT TOP (300) T._Fld72RRef AS item, P.price
FROM dbo._AccumRgT74 AS T
CROSS APPLY (
    SELECT TOP (1) _Fld92 AS price FROM dbo._InfoRg90 WHERE _Fld91RRef = T._Fld72RRef ORDER BY _Period DESC
) AS P
WHERE T._Period = '59991101' AND T._Fld71RRef = %s AND T._Fld73 >= 10
ORDER BY T._Fld73 DESC
"""


@dataclass(frozen=True)
class Basket:
    identity: bytes
    parameters: tuple[sql.Value, ...]
    began: float


@dataclass(frozen=True)
class Sale:
    identity: bytes
    confirmed_at: float  # on time.monotonic()
    took_s: float


@dataclass
class Report:
    seconds: float
    sales: list[Sale] = field(default_factory=list)
    # Customers who got nothing, because the shelf was empty.
    refused: int = 0
    # Sales whose confirmation was lost with the connection, and that were there when the cashier asked again.
    found_again: int = 0
    errors: Counter[str] = field(default_factory=Counter)

    @property
    def per_second(self) -> float:
        return len(self.sales) / self.seconds if self.seconds else 0.0

    def pauses(self, longer_than_s: float = 0.0) -> list[tuple[float, float]]:
        """The times in which no cashier anywhere got a confirmation: when each began, and its seconds."""
        times = sorted(sale.confirmed_at for sale in self.sales)
        steps = itertools.pairwise(times)
        return [(earlier, later - earlier) for earlier, later in steps if later - earlier > longer_than_s]

    def __str__(self) -> str:
        text = (
            f"{len(self.sales)} sales, {self.per_second:.1f} a second, the longest pause {self.longest_pause_s:.1f} s"
        )
        if self.refused:
            text += f", and {self.refused} customers left because the shelf was empty (opslab load --replace fills it)"
        return text

    @property
    def longest_pause_s(self) -> float:
        return max((length_s for _, length_s in self.pauses()), default=self.seconds)

    def took_ms(self, share: float) -> float:
        """The time that this share of all sales stayed under."""
        times = sorted(sale.took_s for sale in self.sales)
        return times[min(int(len(times) * share), len(times) - 1)] * 1000 if times else 0.0


class Crew:
    """Cashiers at work in the background, each with a connection of his own."""

    def __init__(self, cashiers: int = 8, per_second: float = 20) -> None:
        if cashiers < 1 or per_second <= 0:
            raise LabError("There has to be at least one cashier, and more than no sales")
        self._pause_s = cashiers / per_second
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._failures: list[Exception] = []
        self._report = Report(0)
        with sql.connect(lab.LISTENER.name, DATABASE, user=USER, name=PROGRAM) as session:
            places = [row["place"] for row in session.rows(SHOPS)]
            if not places:
                raise LabError("No shop has anything left to sell. Make a new history: opslab load --replace")
            self._party = session.value("SELECT _IDRRef FROM dbo._Reference20 WHERE _Code = N'000000001'")
            self._shelves = [
                (place, session.rows(SHELF, (place,))) for place in (places[n % len(places)] for n in range(cashiers))
            ]
        self._run = uuid.uuid4().hex[:4].upper()
        self._threads = [threading.Thread(target=self._work, args=(number,), daemon=True) for number in range(cashiers)]

    def start(self) -> None:
        self._began = time.monotonic()
        for thread in self._threads:
            thread.start()

    def stop(self) -> Report:
        """Lets everybody finish the sale they are at."""
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=120)
        if self._failures:
            raise LabError(f"A cashier stopped working: {self._failures[0]}") from self._failures[0]
        self._report.seconds = time.monotonic() - self._began
        return self._report

    @property
    def sold(self) -> int:
        return len(self._report.sales)

    def _work(self, number: int) -> None:
        try:
            self._sell_until_stopped(number)
        except Exception as error:  # noqa: BLE001 - a thread that dies has to say so, and stop() raises it
            self._failures.append(error)

    def _sell_until_stopped(self, number: int) -> None:
        baskets = self._baskets(number)
        basket: Basket | None = None
        while True:
            try:
                with sql.connect(
                    lab.LISTENER.name, DATABASE, user=USER, name=PROGRAM,
                    timeout_s=ANSWER_TIMEOUT_S, login_timeout_s=LOGIN_TIMEOUT_S,
                ) as session:  # fmt: skip
                    # The same basket until there is an answer, also after the order to stop.
                    while (basket := basket or next(baskets, None)) is not None:
                        self._note(basket, session.value(SELL, basket.parameters))
                        basket = None
                    return
            except sql.SqlError as error:
                with self._lock:
                    self._report.errors[f"{error.number}: {error.text.splitlines()[0][:80]}"] += 1
                if basket is not None and self._stop.is_set() and time.monotonic() - basket.began > GIVE_UP_AFTER_S:
                    raise
                time.sleep(PAUSE_BEFORE_RETRY_S)

    def _baskets(self, number: int) -> Iterator[Basket]:
        """The next customer comes when it is time for him, or right away if there is a queue."""
        chance = random.Random(number)
        place, shelf = self._shelves[number]
        due = time.monotonic() + chance.random() * self._pause_s
        for count in itertools.count(1):
            if self._stop.wait(max(0.0, due - time.monotonic())):
                return
            due = max(due + self._pause_s, time.monotonic() - self._pause_s)
            lines = [
                {"LineNumber": line, "Item": item["item"].hex(), "Quantity": 1, "Price": str(item["price"])}
                for line, item in enumerate(chance.sample(shelf, k=min(chance.randint(1, 4), len(shelf))), 1)
            ]
            identity = uuid.uuid4().bytes
            receipt = f"{self._run}{number:02d}{count:05d}"
            yield Basket(identity, (identity, receipt, place, self._party, json.dumps(lines)), time.monotonic())

    def _note(self, basket: Basket, answer: str) -> None:
        now = time.monotonic()
        with self._lock:
            if answer == "not enough":
                self._report.refused += 1
                return
            self._report.found_again += answer == "was there"
            self._report.sales.append(Sale(basket.identity, now, now - basket.began))


def missing(sales: Sequence[Sale], server: str = lab.LISTENER.name, database: str = DATABASE) -> list[str]:
    """Which of the confirmed sales a database does not have. The list has to be empty after any outage."""
    lost: list[str] = []
    with sql.connect(server, database) as session:
        for start in range(0, len(sales), 2000):
            wanted = json.dumps([sale.identity.hex() for sale in sales[start : start + 2000]])
            lost += [
                row["id"]
                for row in session.rows(
                    "SELECT W.value AS id FROM OPENJSON(%s) AS W WHERE NOT EXISTS"
                    " (SELECT 1 FROM dbo._Document40 AS D WHERE D._IDRRef = CONVERT(binary(16), W.value, 2))",
                    (wanted,),
                )
            ]
    return lost
