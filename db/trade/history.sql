-- Fills the empty trade database with the history of a made-up chain of tool shops, up to yesterday. The same numbers
-- give the same history every time, because everything random in it comes from MD5 of a row's own key.
--
-- The books are right at every moment: at the beginning of a month goods come from the suppliers into the warehouse,
-- at the beginning of a week they go to the shops, and only then are they sold.
SET NOCOUNT, XACT_ABORT ON;
IF EXISTS (SELECT 1 FROM dbo._Document40)
    THROW 55093, 'There is a history in this database already.', 1;
GO
-- The server gives each query of the trade system one core. This one may have more, and gives them back at the end.
ALTER DATABASE SCOPED CONFIGURATION SET MAXDOP = 4;

-- Indexes are cheaper to build once at the end than to keep in order all the way.
DECLARE @Sql nvarchar(max);
SELECT @Sql = STRING_AGG(
    CONVERT(nvarchar(max), CONCAT(N'ALTER INDEX ', QUOTENAME(I.name), N' ON dbo.', QUOTENAME(T.name), N' DISABLE;')), N' '
)
FROM sys.indexes AS I
INNER JOIN sys.tables AS T ON T.object_id = I.object_id
WHERE I.type = 2 AND T.name LIKE N'[_]%';
EXEC sys.sp_executesql @Sql;

CREATE TABLE #Place (PlaceNo int NOT NULL PRIMARY KEY, Ref binary(16) NOT NULL, Size float NOT NULL);     -- 0 is the warehouse
CREATE TABLE #Party (PartyNo int NOT NULL PRIMARY KEY, Ref binary(16) NOT NULL);
CREATE TABLE #Category (CategoryNo int NOT NULL PRIMARY KEY, Name nvarchar(60) NOT NULL, Price int NOT NULL);
CREATE TABLE #Item (ItemNo int NOT NULL PRIMARY KEY, Ref binary(16) NOT NULL, Price numeric(15, 2) NOT NULL, SupplierNo int NOT NULL);

INSERT INTO dbo._Enum27 (_IDRRef, _EnumOrder)
VALUES (HASHBYTES('MD5', 'kind0'), 0), (HASHBYTES('MD5', 'kind1'), 1);      -- a shop, a warehouse

INSERT INTO #Place (PlaceNo, Ref, Size)
SELECT value, HASHBYTES('MD5', CONCAT('place', value)), 0.5 + (value * 37 % 100) / 100.0
FROM GENERATE_SERIES(0, $(SHOPS));

INSERT INTO dbo._Reference25 (_IDRRef, _Marked, _Code, _Description, _Fld26RRef)
SELECT
    P.Ref, 0x00, RIGHT(CONCAT(N'00000000', P.PlaceNo + 1), 9),
    IIF(P.PlaceNo = 0, N'Центральний склад', CONCAT(N'Магазин ', RIGHT(CONCAT(N'0', P.PlaceNo), 3), N', ', C.City)),
    IIF(P.PlaceNo = 0, HASHBYTES('MD5', 'kind1'), HASHBYTES('MD5', 'kind0'))
FROM #Place AS P
INNER JOIN
(
    VALUES
        (0, N'Київ'), (1, N'Львів'), (2, N'Дніпро'), (3, N'Одеса'), (4, N'Харків'), (5, N'Вінниця'), (6, N'Полтава'),
        (7, N'Черкаси'), (8, N'Житомир'), (9, N'Рівне'), (10, N'Луцьк'), (11, N'Тернопіль'), (12, N'Хмельницький'),
        (13, N'Чернівці'), (14, N'Ужгород'), (15, N'Івано-Франківськ'), (16, N'Кропивницький'), (17, N'Суми'),
        (18, N'Чернігів'), (19, N'Запоріжжя')
) AS C (CityNo, City) ON C.CityNo = P.PlaceNo % 20;

-- Number 1 stands for everybody who pays at the till without a name, which is nine receipts out of ten. 2 to 41 are
-- the suppliers. The rest are companies that buy on account.
INSERT INTO #Party (PartyNo, Ref)
SELECT value, HASHBYTES('MD5', CONCAT('party', value)) FROM GENERATE_SERIES(1, 41 + $(ITEMS) / 20);

INSERT INTO dbo._Reference20 (_IDRRef, _Marked, _Code, _Description, _Fld21)
SELECT
    Ref, 0x00, RIGHT(CONCAT(N'00000000', PartyNo), 9),
    CASE
        WHEN PartyNo = 1 THEN N'Роздрібний покупець'
        WHEN PartyNo <= 41 THEN CONCAT(N'ТОВ "Постачальник ', PartyNo - 1, N'"')
        ELSE CONCAT(N'ТОВ "Будівельна компанія ', PartyNo - 41, N'"')
    END,
    IIF(PartyNo = 1, N'', CONVERT(nvarchar(12), 10000000 + PartyNo))
FROM #Party;

INSERT INTO #Category (CategoryNo, Name, Price)
VALUES
    (0, N'Дриль ударний', 1900), (1, N'Шуруповерт акумуляторний', 2600), (2, N'Болгарка', 2100), (3, N'Перфоратор', 3900),
    (4, N'Пила дискова', 3400), (5, N'Лобзик електричний', 2200), (6, N'Шліфмашина', 2000), (7, N'Мультитул', 2700),
    (8, N'Бензопила', 5200), (9, N'Тример садовий', 4300), (10, N'Генератор', 14900), (11, N'Компресор', 6800),
    (12, N'Зварювальний апарат', 5600), (13, N'Акумулятор 20 В', 1100), (14, N'Зарядний пристрій', 800),
    (15, N'Диск відрізний', 45), (16, N'Свердло по металу', 60), (17, N'Набір біт', 240), (18, N'Рулетка 5 м', 160),
    (19, N'Рукавиці робочі', 75);

INSERT INTO #Item (ItemNo, Ref, Price, SupplierNo)
SELECT N.value, H.Ref, ROUND(C.Price * (0.6 + CONVERT(int, SUBSTRING(H.Ref, 1, 1)) / 200.0), 0), 2 + N.value % 40
FROM GENERATE_SERIES(1, $(ITEMS)) AS N
CROSS APPLY (SELECT HASHBYTES('MD5', CONCAT('item', N.value)) AS Ref) AS H
INNER JOIN #Category AS C ON C.CategoryNo = N.value % 20;

INSERT INTO dbo._Reference10 (_IDRRef, _Marked, _ParentIDRRef, _Folder, _Code, _Description, _Fld11)
SELECT
    HASHBYTES('MD5', CONCAT('category', CategoryNo)), 0x00, 0x00, 0x00,
    CONCAT(N'К-', RIGHT(CONCAT(N'0000000', CategoryNo), 7)), Name, N''
FROM #Category
UNION ALL
SELECT
    I.Ref, 0x00, HASHBYTES('MD5', CONCAT('category', C.CategoryNo)), 0x01, CONCAT(N'Т-', RIGHT(CONCAT(N'0000000', I.ItemNo), 7)),
    CONCAT(C.Name, N' М-', 100 + I.ItemNo), CONCAT(N'8', RIGHT(CONCAT(N'00000000', I.ItemNo * 7), 8))
FROM #Item AS I
INNER JOIN #Category AS C ON C.CategoryNo = I.ItemNo % 20;
GO
DECLARE @FirstDay date = DATEADD(DAY, -$(DAYS), CONVERT(date, SYSUTCDATETIME()));
DECLARE @Yesterday date = DATEADD(DAY, -1, CONVERT(date, SYSUTCDATETIME()));
DECLARE @Month date = DATEFROMPARTS(YEAR(@FirstDay), MONTH(@FirstDay), 1), @MonthNo int = 0;
DECLARE @From date, @Till date, @Companies int = $(ITEMS) / 20, @Done char(7);

CREATE TABLE #Sale
(
    Ref binary(16) NOT NULL, PlaceNo int NOT NULL, PartyNo int NOT NULL, At datetime2(0) NOT NULL, Number nchar(11) NOT NULL,
    Lines int NOT NULL
);
CREATE TABLE #Line
(
    Ref binary(16) NOT NULL, LineNumber int NOT NULL, PlaceNo int NOT NULL, At datetime2(0) NOT NULL, ItemNo int NOT NULL,
    ItemRef binary(16) NOT NULL, Quantity int NOT NULL, Price numeric(15, 2) NOT NULL
);
CREATE TABLE #Moved
(
    Ref binary(16) NOT NULL, LineNumber int NOT NULL, PlaceNo int NOT NULL, At datetime2(0) NOT NULL, ItemNo int NOT NULL,
    Quantity int NOT NULL
);
CREATE TABLE #Bought
(
    Ref binary(16) NOT NULL, LineNumber int NOT NULL, SupplierNo int NOT NULL, At datetime2(0) NOT NULL, ItemNo int NOT NULL,
    Quantity int NOT NULL, Price numeric(15, 2) NOT NULL
);
CREATE TABLE #Stock (PlaceNo int NOT NULL, ItemNo int NOT NULL, Quantity int NOT NULL, PRIMARY KEY (PlaceNo, ItemNo));

WHILE @Month <= @Yesterday
BEGIN
    SET @From = GREATEST(@Month, @FirstDay);
    SET @Till = LEAST(EOMONTH(@Month), @Yesterday);
    TRUNCATE TABLE #Sale;
    TRUNCATE TABLE #Line;
    TRUNCATE TABLE #Moved;
    TRUNCATE TABLE #Bought;

    -- What was sold. More on Saturdays and Sundays, more in large shops, from nine in the morning to eight at night.
    INSERT INTO #Sale WITH (TABLOCK) (Ref, PlaceNo, PartyNo, At, Number, Lines)
    SELECT
        H.Ref, P.PlaceNo,
        IIF(SUBSTRING(H.Ref, 2, 1) < 0xE6, 1,
            42 + CONVERT(int, FLOOR(@Companies * POWER(CONVERT(int, SUBSTRING(H.Ref, 3, 2)) / CONVERT(float, 65536), 2)))),
        DATEADD(SECOND, 9 * 3600 + CONVERT(int, 39600.0 * R.value / (C.Receipts + 1)), CONVERT(datetime2(0), D.Day)),
        CONCAT(
            RIGHT(CONCAT('0', P.PlaceNo), 2), '-', RIGHT(CONCAT('0000', DATEDIFF(DAY, @FirstDay, D.Day)), 4),
            RIGHT(CONCAT('0000', R.value), 4)
        ),
        1 + CONVERT(int, SUBSTRING(H.Ref, 1, 1)) % 4
    FROM GENERATE_SERIES(0, DATEDIFF(DAY, @From, @Till)) AS N
    CROSS APPLY (SELECT DATEADD(DAY, N.value, @From) AS Day) AS D
    INNER JOIN #Place AS P ON P.PlaceNo > 0
    CROSS APPLY (SELECT CONVERT(int, $(RECEIPTS) * P.Size * IIF(DATEDIFF(DAY, 0, D.Day) % 7 >= 5, 1.4, 1.0)) AS Receipts) AS C
    CROSS APPLY GENERATE_SERIES(1, C.Receipts) AS R
    CROSS APPLY (SELECT HASHBYTES('MD5', CONCAT('sale', D.Day, '-', P.PlaceNo, '-', R.value)) AS Ref) AS H;

    -- A few items are in nearly every receipt and most in hardly any, as in every shop. Prices rise by a hundredth a month.
    INSERT INTO #Line WITH (TABLOCK) (Ref, LineNumber, PlaceNo, At, ItemNo, ItemRef, Quantity, Price)
    SELECT
        S.Ref, L.value, S.PlaceNo, S.At, I.ItemNo, I.Ref, IIF(I.Price < 400, 1 + CONVERT(int, SUBSTRING(H.Hash, 5, 1)) % 5, 1),
        ROUND(I.Price * (1 + @MonthNo * 0.01), 0)
    FROM #Sale AS S
    CROSS APPLY GENERATE_SERIES(1, S.Lines) AS L
    CROSS APPLY (SELECT HASHBYTES('MD5', S.Ref + CONVERT(binary(1), L.value)) AS Hash) AS H
    INNER JOIN #Item AS I
        ON I.ItemNo = 1 + CONVERT(int, FLOOR($(ITEMS) * POWER(CONVERT(bigint, SUBSTRING(H.Hash, 1, 4)) / CONVERT(float, 4294967296), 2.5)));

    -- Every week each shop gets what it is going to sell in it, and three more of each. What is small and cheap comes in
    -- boxes. The cashiers of the drills live on that, and with three of each their shelves were empty after an hour.
    INSERT INTO #Moved WITH (TABLOCK) (Ref, LineNumber, PlaceNo, At, ItemNo, Quantity)
    SELECT
        HASHBYTES('MD5', CONCAT('transfer', W.WeekStart, '-', L.PlaceNo)),
        ROW_NUMBER() OVER (PARTITION BY L.PlaceNo, W.WeekStart ORDER BY L.ItemNo), L.PlaceNo,
        DATEADD(HOUR, 6, CONVERT(datetime2(0), W.WeekStart)), L.ItemNo, SUM(L.Quantity) + IIF(MAX(L.Price) < 400, 200, 3)
    FROM #Line AS L
    CROSS APPLY (SELECT DATEADD(DAY, (DAY(L.At) - 1) / 7 * 7, @Month) AS WeekStart) AS W
    GROUP BY L.PlaceNo, W.WeekStart, L.ItemNo;

    -- Every month the warehouse gets what the shops are going to take out of it, and a tenth more.
    INSERT INTO #Bought WITH (TABLOCK) (Ref, LineNumber, SupplierNo, At, ItemNo, Quantity, Price)
    SELECT
        HASHBYTES('MD5', CONCAT('purchase', @Month, '-', I.SupplierNo)), ROW_NUMBER() OVER (PARTITION BY I.SupplierNo ORDER BY I.ItemNo),
        I.SupplierNo, DATEADD(HOUR, 5, CONVERT(datetime2(0), @Month)), I.ItemNo, CONVERT(int, CEILING(SUM(M.Quantity) * 1.1)),
        ROUND(I.Price * (1 + @MonthNo * 0.01) * 0.7, 2)
    FROM #Moved AS M
    INNER JOIN #Item AS I ON I.ItemNo = M.ItemNo
    GROUP BY I.ItemNo, I.SupplierNo, I.Price;

    INSERT INTO dbo._InfoRg90 (_Period, _Fld91RRef, _Fld92)
    SELECT DATEADD(YEAR, 2000, CONVERT(datetime2(0), @Month)), Ref, ROUND(Price * (1 + @MonthNo * 0.01), 0) FROM #Item;

    -- The documents.
    INSERT INTO dbo._Document40 WITH (TABLOCK)
        (_IDRRef, _Marked, _Date_Time, _NumberPrefix, _Number, _Posted, _Fld41RRef, _Fld42RRef, _Fld43)
    SELECT
        S.Ref, 0x00, DATEADD(YEAR, 2000, S.At), DATEFROMPARTS(YEAR(S.At) + 2000, 1, 1), S.Number, 0x01, P.Ref, C.Ref, L.Total
    FROM #Sale AS S
    INNER JOIN (SELECT Ref, SUM(Quantity * Price) AS Total FROM #Line GROUP BY Ref) AS L ON L.Ref = S.Ref
    INNER JOIN #Place AS P ON P.PlaceNo = S.PlaceNo
    INNER JOIN #Party AS C ON C.PartyNo = S.PartyNo;
    INSERT INTO dbo._Document40_VT44 WITH (TABLOCK) (_Document40_IDRRef, _KeyField, _LineNo45, _Fld46RRef, _Fld47, _Fld48, _Fld49)
    SELECT Ref, CONVERT(binary(4), LineNumber), LineNumber, ItemRef, Quantity, Price, Quantity * Price FROM #Line;

    INSERT INTO dbo._Document50 (_IDRRef, _Marked, _Date_Time, _NumberPrefix, _Number, _Posted, _Fld51RRef, _Fld52RRef, _Fld53)
    SELECT
        B.Ref, 0x00, DATEADD(YEAR, 2000, B.At), DATEFROMPARTS(YEAR(B.At) + 2000, 1, 1),
        CONCAT('PN-', RIGHT(CONCAT('00000000', @MonthNo * 100 + B.SupplierNo), 8)), 0x01, W.Ref, C.Ref, SUM(B.Quantity * B.Price)
    FROM #Bought AS B
    INNER JOIN #Party AS C ON C.PartyNo = B.SupplierNo
    INNER JOIN #Place AS W ON W.PlaceNo = 0
    GROUP BY B.Ref, B.At, B.SupplierNo, W.Ref, C.Ref;
    INSERT INTO dbo._Document50_VT54 (_Document50_IDRRef, _KeyField, _LineNo55, _Fld56RRef, _Fld57, _Fld58, _Fld59)
    SELECT B.Ref, CONVERT(binary(4), B.LineNumber), B.LineNumber, I.Ref, B.Quantity, B.Price, B.Quantity * B.Price
    FROM #Bought AS B
    INNER JOIN #Item AS I ON I.ItemNo = B.ItemNo;

    INSERT INTO dbo._Document60 (_IDRRef, _Marked, _Date_Time, _NumberPrefix, _Number, _Posted, _Fld61RRef, _Fld62RRef)
    SELECT DISTINCT
        M.Ref, 0x00, DATEADD(YEAR, 2000, M.At), DATEFROMPARTS(YEAR(M.At) + 2000, 1, 1),
        CONCAT('PM-', RIGHT(CONCAT('00000000', DATEDIFF(DAY, '20200101', M.At) * 100 + M.PlaceNo), 8)), 0x01, W.Ref, P.Ref
    FROM #Moved AS M
    INNER JOIN #Place AS P ON P.PlaceNo = M.PlaceNo
    INNER JOIN #Place AS W ON W.PlaceNo = 0;
    INSERT INTO dbo._Document60_VT64 WITH (TABLOCK) (_Document60_IDRRef, _KeyField, _LineNo65, _Fld66RRef, _Fld67)
    SELECT M.Ref, CONVERT(binary(4), M.LineNumber), M.LineNumber, I.Ref, M.Quantity
    FROM #Moved AS M
    INNER JOIN #Item AS I ON I.ItemNo = M.ItemNo;

    -- Their movements. A transfer has two for each line: out of the warehouse and into the shop.
    INSERT INTO dbo._AccumRg70 WITH (TABLOCK)
        (_Period, _RecorderTRef, _RecorderRRef, _LineNo, _Active, _RecordKind, _Fld71RRef, _Fld72RRef, _Fld73)
    SELECT DATEADD(YEAR, 2000, L.At), 0x00000028, L.Ref, L.LineNumber, 0x01, 1, P.Ref, L.ItemRef, L.Quantity
    FROM #Line AS L
    INNER JOIN #Place AS P ON P.PlaceNo = L.PlaceNo
    UNION ALL
    SELECT DATEADD(YEAR, 2000, B.At), 0x00000032, B.Ref, B.LineNumber, 0x01, 0, W.Ref, I.Ref, B.Quantity
    FROM #Bought AS B
    INNER JOIN #Item AS I ON I.ItemNo = B.ItemNo
    INNER JOIN #Place AS W ON W.PlaceNo = 0
    UNION ALL
    SELECT DATEADD(YEAR, 2000, M.At), 0x0000003C, M.Ref, M.LineNumber * 2 - V.IsIn, 0x01, 1 - V.IsIn, P.Ref, I.Ref, M.Quantity
    FROM #Moved AS M
    CROSS JOIN (VALUES (0), (1)) AS V (IsIn)
    INNER JOIN #Item AS I ON I.ItemNo = M.ItemNo
    INNER JOIN #Place AS P ON P.PlaceNo = IIF(V.IsIn = 1, M.PlaceNo, 0);

    INSERT INTO dbo._AccumRg80 WITH (TABLOCK)
        (_Period, _RecorderTRef, _RecorderRRef, _LineNo, _Active, _Fld81RRef, _Fld82RRef, _Fld83, _Fld84)
    SELECT DATEADD(YEAR, 2000, L.At), 0x00000028, L.Ref, L.LineNumber, 0x01, P.Ref, L.ItemRef, L.Quantity, L.Quantity * L.Price
    FROM #Line AS L
    INNER JOIN #Place AS P ON P.PlaceNo = L.PlaceNo;

    INSERT INTO dbo._AccumRgTn85 WITH (TABLOCK) (_Period, _Fld81RRef, _Fld82RRef, _Fld83, _Fld84, _Splitter)
    SELECT DATEADD(YEAR, 2000, CONVERT(datetime2(0), @Month)), P.Ref, L.ItemRef, SUM(L.Quantity), SUM(L.Quantity * L.Price), 0
    FROM #Line AS L
    INNER JOIN #Place AS P ON P.PlaceNo = L.PlaceNo
    GROUP BY P.Ref, L.ItemRef;

    -- What is left at the end of the month is the total that the next one begins with.
    MERGE INTO #Stock AS S
    USING
    (
        SELECT PlaceNo, ItemNo, SUM(Quantity) AS Quantity
        FROM
        (
            SELECT PlaceNo, ItemNo, Quantity FROM #Moved
            UNION ALL
            SELECT 0, ItemNo, -Quantity FROM #Moved
            UNION ALL
            SELECT 0, ItemNo, Quantity FROM #Bought
            UNION ALL
            SELECT PlaceNo, ItemNo, -Quantity FROM #Line
        ) AS M
        GROUP BY PlaceNo, ItemNo
    ) AS M
        ON M.PlaceNo = S.PlaceNo AND M.ItemNo = S.ItemNo
    WHEN MATCHED THEN UPDATE SET Quantity = S.Quantity + M.Quantity
    WHEN NOT MATCHED THEN INSERT (PlaceNo, ItemNo, Quantity) VALUES (M.PlaceNo, M.ItemNo, M.Quantity);

    INSERT INTO dbo._AccumRgT74 WITH (TABLOCK) (_Period, _Fld71RRef, _Fld72RRef, _Fld73, _Splitter)
    SELECT T.Period, P.Ref, I.Ref, S.Quantity, 0
    FROM #Stock AS S
    INNER JOIN #Place AS P ON P.PlaceNo = S.PlaceNo
    INNER JOIN #Item AS I ON I.ItemNo = S.ItemNo
    INNER JOIN
    (
        SELECT DATEADD(YEAR, 2000, CONVERT(datetime2(0), DATEADD(MONTH, 1, @Month))) AS Period WHERE EOMONTH(@Month) <= @Yesterday
        UNION ALL
        SELECT CONVERT(datetime2(0), '59991101') WHERE EOMONTH(@Month) >= @Yesterday
    ) AS T ON S.Quantity <> 0;

    SET @Done = CONVERT(char(7), @Month, 126);
    RAISERROR (@Done, 0, 1) WITH NOWAIT;
    SET @Month = DATEADD(MONTH, 1, @Month);
    SET @MonthNo += 1;
END;
GO
DECLARE @Sql nvarchar(max);
SELECT @Sql = STRING_AGG(CONVERT(nvarchar(max), CONCAT(N'ALTER INDEX ALL ON dbo.', QUOTENAME(name), N' REBUILD;')), N' ')
FROM sys.tables
WHERE name LIKE N'[_]%' AND name <> N'_YearOffset';
EXEC sys.sp_executesql @Sql;

ALTER DATABASE SCOPED CONFIGURATION SET MAXDOP = 0;
