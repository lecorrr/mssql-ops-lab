-- One table with the movements of a year, a partition and a filegroup for each month. What is done to a database of this
-- size is done to a month at a time: loading, checking, rebuilding, backing up, restoring, throwing away.
SET NOCOUNT ON;

CREATE PARTITION FUNCTION ByMonth (datetime2(0)) AS RANGE RIGHT FOR VALUES
(
    '2026-01-01', '2026-02-01', '2026-03-01', '2026-04-01', '2026-05-01', '2026-06-01',
    '2026-07-01', '2026-08-01', '2026-09-01', '2026-10-01', '2026-11-01', '2026-12-01'
);
-- Before the first month there is nothing, and that nothing needs a place too.
CREATE PARTITION SCHEME ByMonth AS PARTITION ByMonth TO
    ([PRIMARY], M01, M02, M03, M04, M05, M06, M07, M08, M09, M10, M11, M12);

CREATE TABLE dbo.Movement
(
    MovedAt    datetime2(0)   NOT NULL,
    MovementId bigint         NOT NULL,
    PlaceId    int            NOT NULL,
    ItemId     int            NOT NULL,
    DocumentId binary(16)     NOT NULL,
    Quantity   decimal(15, 3) NOT NULL,
    Amount     decimal(15, 2) NOT NULL,
    Details    nvarchar(120)  NOT NULL,
    CONSTRAINT PK_Movement PRIMARY KEY CLUSTERED (MovedAt, MovementId) ON ByMonth (MovedAt)
);
CREATE INDEX IX_Movement_Item ON dbo.Movement (ItemId, MovedAt) INCLUDE (Quantity, Amount)
WITH (STATISTICS_INCREMENTAL = ON) ON ByMonth (MovedAt);
