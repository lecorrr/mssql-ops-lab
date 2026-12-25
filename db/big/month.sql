-- Fills one month beside the large table and then hands it over. Nobody who works with the table waits meanwhile, and
-- because the new table is locked, SQL Server writes only the finished pages and not every row into the log.
SET NOCOUNT, XACT_ABORT ON;

CREATE TABLE dbo.Month$(MONTH)
(
    MovedAt    datetime2(0)   NOT NULL,
    MovementId bigint         NOT NULL,
    PlaceId    int            NOT NULL,
    ItemId     int            NOT NULL,
    DocumentId binary(16)     NOT NULL,
    Quantity   decimal(15, 3) NOT NULL,
    Amount     decimal(15, 2) NOT NULL,
    Details    nvarchar(120)  NOT NULL,
    CONSTRAINT PK_Month$(MONTH) PRIMARY KEY CLUSTERED (MovedAt, MovementId) ON M$(MONTH),
    -- The proof that every row belongs into the partition. Without it the table cannot be handed over.
    CONSTRAINT CK_Month$(MONTH) CHECK (
        MovedAt >= '2026-$(MONTH)-01' AND MovedAt < DATEADD(MONTH, 1, CONVERT(datetime2(0), '2026-$(MONTH)-01'))
    )
);

-- SQL Server sorts what it is given, although it comes in the right order already. Half a million rows are sorted in
-- memory. A whole month would need more than there is and go through tempdb.
DECLARE @Rows bigint = CONVERT(bigint, $(CHUNKS)) * $(AT_ONCE), @Done bigint = 0;
WHILE @Done < @Rows
BEGIN
    INSERT INTO dbo.Month$(MONTH) WITH (TABLOCK) (MovedAt, MovementId, PlaceId, ItemId, DocumentId, Quantity, Amount, Details)
    SELECT
        -- 28 days, because that is how many every month has.
        DATEADD(SECOND, CONVERT(int, (N.Number - 1) * 28 * 86400 / @Rows), CONVERT(datetime2(0), '2026-$(MONTH)-01')),
        CONVERT(bigint, $(MONTH)) * 100000000000 + N.Number,
        1 + CONVERT(int, R.First % 300),
        1 + CONVERT(int, R.Second % 200000),
        CONVERT(binary(4), R.First) + CONVERT(binary(4), R.Second) + CONVERT(binary(8), N.Number * 6700417),
        1 + CONVERT(int, R.First % 20),
        CONVERT(int, R.Second % 1500000) / 100.0,
        CONCAT(N'Чек ', N.Number, N', каса ', 1 + R.First % 4, N', касир ', R.First, N', зміна ', R.Second, N', оплата карткою, без знижки')
    -- A constant, not a variable: only when SQL Server knows that many rows are coming does it write whole pages. With a
    -- variable here the log got 170 MB for each half a million rows, and with a constant it gets one.
    FROM GENERATE_SERIES(1, $(AT_ONCE)) AS S
    CROSS APPLY (SELECT @Done + S.value AS Number) AS N
    -- Numbers that look like chance and are the same in every run.
    CROSS APPLY (SELECT N.Number * 2654435761 % 4294967296 AS First, N.Number * 1597334677 % 4294967296 AS Second) AS R
    OPTION (MAXDOP 1);
    SET @Done += $(AT_ONCE);
END;

CREATE INDEX IX_Month$(MONTH)_Item ON dbo.Month$(MONTH) (ItemId, MovedAt) INCLUDE (Quantity, Amount)
WITH (SORT_IN_TEMPDB = ON) ON M$(MONTH);
ALTER TABLE dbo.Month$(MONTH) SWITCH TO dbo.Movement PARTITION $PARTITION.ByMonth('2026-$(MONTH)-01');
DROP TABLE dbo.Month$(MONTH);
