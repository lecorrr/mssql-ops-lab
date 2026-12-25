-- What the packages call before and after they copy rows. Integration Services moves, T-SQL decides.
--
-- EXECUTE AS OWNER is on the procedures that empty a table or split a partition. SQL Server wants ALTER for that, from
-- whoever calls, and the login of the packages does not have it.

-- Begins a run and empties the staging tables of that package.
CREATE OR ALTER PROCEDURE etl.StartRun
    @Package  varchar(30),
    @FileName nvarchar(260) = NULL
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    -- Two runs never overlap, so one that is still "running" broke off without a word.
    UPDATE etl.Run
    SET
        Outcome = 'failed', FinishedAt = SYSUTCDATETIME(),
        Error = N'It never finished. The journal of warehouse-load.service has the reason.'
    WHERE Package = @Package AND Outcome = 'running';

    IF @Package = 'Dimensions'
    BEGIN
        TRUNCATE TABLE stage.Item;
        TRUNCATE TABLE stage.Shop;
        TRUNCATE TABLE stage.Customer;
    END;
    ELSE IF @Package = 'Sales'
        TRUNCATE TABLE stage.Sale;
    ELSE IF @Package = 'SupplierPrices'
    BEGIN
        TRUNCATE TABLE stage.SupplierPrice;
        TRUNCATE TABLE stage.RejectedLine;
    END;
    ELSE
        THROW 57002, 'There is no package of that name.', 1;

    INSERT INTO etl.Run (Package, FileName) VALUES (@Package, @FileName);
    SELECT CONVERT(int, SCOPE_IDENTITY()) AS RunId;
END;
GO
-- Says from which rowversion of the source to go on. 0 is everything.
--
-- A number means something only within one history of the source. After a restore the source counts on from an earlier
-- number and gives numbers out again that were seen here before, so the sales with them would never be loaded, and what
-- was loaded last may never have happened. SQL Server has a GUID for this, the recovery fork. A restore begins a new one.
-- A failover does not, and it is the same on every replica.
CREATE OR ALTER PROCEDURE etl.FindStart
    @RunId      int,
    @SourceFork uniqueidentifier
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @FromVersion bigint = 0;

    SELECT TOP (1) @FromVersion = IIF(SourceFork = @SourceFork, UpToVersion, 0)
    FROM etl.Run
    WHERE Package = 'Sales' AND Outcome = 'succeeded'
    ORDER BY RunId DESC;

    UPDATE etl.Run SET FromVersion = @FromVersion, SourceFork = @SourceFork WHERE RunId = @RunId;
    SELECT @FromVersion AS FromVersion;
END;
GO
CREATE OR ALTER PROCEDURE etl.FinishRun
    @RunId        int,
    @RowsRead     bigint,
    @RowsWritten  bigint,
    @RowsRejected bigint = 0,
    @UpToVersion  bigint = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE etl.Run
    SET Outcome = 'succeeded', FinishedAt = SYSUTCDATETIME(), RowsRead = @RowsRead, RowsWritten = @RowsWritten,
        RowsRejected = @RowsRejected, UpToVersion = @UpToVersion
    WHERE RunId = @RunId AND Outcome = 'running';
    IF @@ROWCOUNT <> 1
        THROW 57003, 'There is no such run, or it is over already.', 1;
END;
GO
CREATE OR ALTER PROCEDURE etl.PutDimensions
    @RunId    int,
    @RowsRead bigint
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Written bigint = 0;

    -- An empty list is never right. It would not delete anything here, but it means that the source was not read.
    IF NOT EXISTS (SELECT 1 FROM stage.Item) OR NOT EXISTS (SELECT 1 FROM stage.Shop) OR NOT EXISTS (SELECT 1 FROM stage.Customer)
        THROW 57004, 'One of the three lists came in empty.', 1;

    BEGIN TRANSACTION;

    UPDATE D SET Code = S.Code, Name = S.Name, Article = S.Article, IsDeleted = S.IsDeleted
    FROM dim.Item AS D
    INNER JOIN stage.Item AS S ON S.Ref = D.ItemRef
    WHERE EXISTS (SELECT S.Code, S.Name, S.Article, S.IsDeleted EXCEPT SELECT D.Code, D.Name, D.Article, D.IsDeleted);
    SET @Written += @@ROWCOUNT;
    INSERT INTO dim.Item (ItemRef, Code, Name, Article, IsDeleted)
    SELECT S.Ref, S.Code, S.Name, S.Article, S.IsDeleted FROM stage.Item AS S
    WHERE NOT EXISTS (SELECT 1 FROM dim.Item AS D WHERE D.ItemRef = S.Ref);
    SET @Written += @@ROWCOUNT;

    UPDATE D SET Code = S.Code, Name = S.Name, IsDeleted = S.IsDeleted
    FROM dim.Shop AS D
    INNER JOIN stage.Shop AS S ON S.Ref = D.ShopRef
    WHERE EXISTS (SELECT S.Code, S.Name, S.IsDeleted EXCEPT SELECT D.Code, D.Name, D.IsDeleted);
    SET @Written += @@ROWCOUNT;
    INSERT INTO dim.Shop (ShopRef, Code, Name, IsDeleted)
    SELECT S.Ref, S.Code, S.Name, S.IsDeleted FROM stage.Shop AS S
    WHERE NOT EXISTS (SELECT 1 FROM dim.Shop AS D WHERE D.ShopRef = S.Ref);
    SET @Written += @@ROWCOUNT;

    UPDATE D SET Code = S.Code, Name = S.Name, IsDeleted = S.IsDeleted
    FROM dim.Customer AS D
    INNER JOIN stage.Customer AS S ON S.Ref = D.CustomerRef
    WHERE EXISTS (SELECT S.Code, S.Name, S.IsDeleted EXCEPT SELECT D.Code, D.Name, D.IsDeleted);
    SET @Written += @@ROWCOUNT;
    INSERT INTO dim.Customer (CustomerRef, Code, Name, IsDeleted)
    SELECT S.Ref, S.Code, S.Name, S.IsDeleted FROM stage.Customer AS S
    WHERE NOT EXISTS (SELECT 1 FROM dim.Customer AS D WHERE D.CustomerRef = S.Ref);
    SET @Written += @@ROWCOUNT;

    EXEC etl.FinishRun @RunId = @RunId, @RowsRead = @RowsRead, @RowsWritten = @Written;
    COMMIT TRANSACTION;
END;
GO
-- Makes a partition for every month from one day to another. A columnstore can only be split where it is empty, so this
-- comes before the rows.
CREATE OR ALTER PROCEDURE etl.EnsurePartitions
    @From  date,
    @Until date
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Month date = DATEFROMPARTS(YEAR(@From), MONTH(@From), 1);

    WHILE @Month <= @Until
    BEGIN
        IF NOT EXISTS
        (
            SELECT 1 FROM sys.partition_functions AS F
            INNER JOIN sys.partition_range_values AS V ON V.function_id = F.function_id
            WHERE F.name = N'ByMonth' AND CONVERT(date, V.value) = @Month
        )
        BEGIN
            ALTER PARTITION SCHEME ByMonth NEXT USED [PRIMARY];
            ALTER PARTITION FUNCTION ByMonth() SPLIT RANGE (@Month);
        END;
        SET @Month = DATEADD(MONTH, 1, @Month);
    END;
END;
GO
-- Puts the changed documents into the fact table: their old lines go, the new ones come. If everything was read again
-- nothing of the old stays.
CREATE OR ALTER PROCEDURE etl.PutSales
    @RunId       int,
    @UpToVersion bigint,
    @RowsRead    bigint
WITH EXECUTE AS OWNER
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @FromVersion bigint, @Written bigint, @From date, @Until date, @Staged bigint;

    SELECT @FromVersion = FromVersion FROM etl.Run WHERE RunId = @RunId;
    IF @FromVersion IS NULL OR @UpToVersion < @FromVersion
        THROW 57005, 'Ask etl.FindStart first where to begin, and read up to a later version than that.', 1;
    SELECT @From = MIN(SoldAt), @Until = MAX(SoldAt), @Staged = COUNT_BIG(*) FROM stage.Sale;
    IF @Staged <> @RowsRead
        THROW 57006, 'Not all rows that were read have arrived in the staging table.', 1;

    IF @Staged > 0
    BEGIN
        -- Two months ahead, so that the first sale of a month does not wait for this.
        SET @Until = DATEADD(MONTH, 2, @Until);
        EXEC etl.EnsurePartitions @From = @From, @Until = @Until;
    END;

    BEGIN TRANSACTION;

    -- A sale of something that no dimension has yet is not left out. The next load of the dimensions gives it a name.
    INSERT INTO dim.Item (ItemRef)
    SELECT DISTINCT S.ItemRef FROM stage.Sale AS S
    WHERE S.ItemRef IS NOT NULL AND NOT EXISTS (SELECT 1 FROM dim.Item AS D WHERE D.ItemRef = S.ItemRef);
    INSERT INTO dim.Shop (ShopRef)
    SELECT DISTINCT S.ShopRef FROM stage.Sale AS S WHERE NOT EXISTS (SELECT 1 FROM dim.Shop AS D WHERE D.ShopRef = S.ShopRef);
    INSERT INTO dim.Customer (CustomerRef)
    SELECT DISTINCT S.CustomerRef FROM stage.Sale AS S
    WHERE NOT EXISTS (SELECT 1 FROM dim.Customer AS D WHERE D.CustomerRef = S.CustomerRef);

    IF @FromVersion > 0
        DELETE F FROM fact.Sale AS F WHERE F.DocumentRef IN (SELECT S.DocumentRef FROM stage.Sale AS S);
    ELSE
        TRUNCATE TABLE fact.Sale;

    INSERT INTO fact.Sale (SoldOn, SoldAt, ShopKey, ItemKey, CustomerKey, Quantity, Amount, DocumentRef, LineNumber)
    SELECT CONVERT(date, S.SoldAt), S.SoldAt, P.ShopKey, I.ItemKey, C.CustomerKey, S.Quantity, S.Amount, S.DocumentRef, S.LineNumber
    FROM stage.Sale AS S
    INNER JOIN dim.Shop AS P ON P.ShopRef = S.ShopRef
    INNER JOIN dim.Item AS I ON I.ItemRef = S.ItemRef
    INNER JOIN dim.Customer AS C ON C.CustomerRef = S.CustomerRef
    WHERE S.IsPosted = 1 AND S.LineNumber IS NOT NULL;
    SET @Written = ROWCOUNT_BIG();

    EXEC etl.FinishRun @RunId = @RunId, @RowsRead = @RowsRead, @RowsWritten = @Written, @UpToVersion = @UpToVersion;
    COMMIT TRANSACTION;
END;
GO
-- A supplier's price list. Lines that make no sense are kept aside with the reason. If there are too many of them the
-- file is not what it should be, and nothing of it is taken.
CREATE OR ALTER PROCEDURE etl.PutSupplierPrices
    @RunId    int,
    @RowsRead bigint,
    @MaxRejectedPercent int = 10
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Written bigint, @Rejected bigint, @Total bigint, @Error nvarchar(400);

    INSERT INTO etl.RejectedRow (RunId, Reason, Line)
    SELECT @RunId, CONCAT(N'a value that cannot be read (', ErrorCode, N')'), COALESCE(Line, N'') FROM stage.RejectedLine;

    WITH Judged AS
    (
        SELECT
            P.Article, P.Name, P.Price, P.ValidFrom, I.ItemKey,
            CASE
                WHEN P.Article IS NULL OR P.ValidFrom IS NULL THEN N'no article or no date'
                WHEN P.Price IS NULL OR P.Price <= 0 THEN N'the price is not above zero'
                WHEN I.ItemKey IS NULL THEN N'an article that nobody here knows'
                WHEN COUNT(*) OVER (PARTITION BY P.Article, P.ValidFrom) > 1 THEN N'more than once in the file'
            END AS Reason
        FROM stage.SupplierPrice AS P
        OUTER APPLY (SELECT MIN(D.ItemKey) AS ItemKey FROM dim.Item AS D WHERE D.Article = P.Article AND D.IsDeleted = 0) AS I
    )
    SELECT * INTO #Judged FROM Judged;

    INSERT INTO etl.RejectedRow (RunId, Reason, Line)
    SELECT @RunId, Reason, CONCAT_WS(N';', Article, Name, Price, ValidFrom) FROM #Judged WHERE Reason IS NOT NULL;

    SELECT @Rejected = COUNT_BIG(*) FROM etl.RejectedRow WHERE RunId = @RunId;
    SELECT @Total = (SELECT COUNT_BIG(*) FROM stage.RejectedLine) + (SELECT COUNT_BIG(*) FROM stage.SupplierPrice);
    IF @Total = 0
        THROW 57007, 'There is not one line in the file.', 1;
    IF @Total <> @RowsRead
        THROW 57006, 'Not all rows that were read have arrived in the staging table.', 1;
    IF @Rejected * 100 > @Total * @MaxRejectedPercent
    BEGIN
        SET @Error = CONCAT(
            N'Nothing was taken from the file: ', @Rejected, N' of ', @Total, N' lines make no sense.',
            N' See etl.RejectedRow for run ', @RunId, N'.'
        );
        UPDATE etl.Run
        SET Outcome = 'failed', FinishedAt = SYSUTCDATETIME(), RowsRead = @RowsRead, RowsRejected = @Rejected, Error = @Error
        WHERE RunId = @RunId;
        THROW 57008, @Error, 1;
    END;

    BEGIN TRANSACTION;
    UPDATE F SET Price = J.Price, RunId = @RunId
    FROM fact.SupplierPrice AS F
    INNER JOIN #Judged AS J ON J.ItemKey = F.ItemKey AND J.ValidFrom = F.ValidFrom
    WHERE J.Reason IS NULL AND F.Price <> J.Price;
    SET @Written = @@ROWCOUNT;
    INSERT INTO fact.SupplierPrice (ItemKey, ValidFrom, Price, RunId)
    SELECT J.ItemKey, J.ValidFrom, J.Price, @RunId FROM #Judged AS J
    WHERE J.Reason IS NULL AND NOT EXISTS (SELECT 1 FROM fact.SupplierPrice AS F WHERE F.ItemKey = J.ItemKey AND F.ValidFrom = J.ValidFrom);
    SET @Written += @@ROWCOUNT;
    EXEC etl.FinishRun @RunId = @RunId, @RowsRead = @RowsRead, @RowsWritten = @Written, @RowsRejected = @Rejected;
    COMMIT TRANSACTION;
END;
GO
-- Has the next run read all sales again. Readers see the old ones until then.
CREATE OR ALTER PROCEDURE etl.StartOver
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE etl.Run SET SourceFork = NULL WHERE Package = 'Sales' AND SourceFork IS NOT NULL;
END;
GO
-- Rows that come in small portions stay in an ordinary B-tree at first. Once a month is over, nothing should be left in
-- it, and the space of deleted lines can be given back.
CREATE OR ALTER PROCEDURE etl.CompressOldMonths
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Partition int, @Sql nvarchar(400);

    DECLARE Loose CURSOR LOCAL STATIC READ_ONLY FORWARD_ONLY FOR
        SELECT G.partition_number
        FROM sys.dm_db_column_store_row_group_physical_stats AS G
        INNER JOIN sys.indexes AS I ON I.object_id = G.object_id AND I.index_id = G.index_id
        WHERE G.object_id = OBJECT_ID(N'fact.Sale') AND I.type = 5
            AND G.partition_number < $PARTITION.ByMonth(CONVERT(date, SYSUTCDATETIME()))
        GROUP BY G.partition_number
        HAVING SUM(IIF(G.state_desc IN (N'OPEN', N'CLOSED'), G.total_rows, 0)) > 0
            OR SUM(COALESCE(G.deleted_rows, 0)) * 10 > SUM(G.total_rows);
    OPEN Loose;
    FETCH NEXT FROM Loose INTO @Partition;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @Sql = CONCAT(
            N'ALTER INDEX CCI_Sale ON fact.Sale REORGANIZE PARTITION = ', @Partition, N' WITH (COMPRESS_ALL_ROW_GROUPS = ON);'
        );
        EXEC sys.sp_executesql @Sql;
        FETCH NEXT FROM Loose INTO @Partition;
    END;
    CLOSE Loose;
    DEALLOCATE Loose;
END;
GO
-- Throws whole months away. It takes no longer for a hundred million rows than for ten, because nothing is deleted row
-- by row: the partition's pages are given back.
CREATE OR ALTER PROCEDURE etl.DropMonths
    @Before date
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Boundary date, @Sql nvarchar(400);

    IF @Before > DATEADD(YEAR, -1, SYSUTCDATETIME())
        THROW 57009, 'The last twelve months stay. Reports compare with the year before.', 1;

    WHILE 1 = 1
    BEGIN
        -- The oldest boundary whose month ends before the day that was given. Everything up to the next one is in partition
        -- 1 and 2, and merging the boundary away leaves them as one.
        SET @Boundary = NULL;
        SELECT TOP (1) @Boundary = CONVERT(date, V.value)
        FROM sys.partition_functions AS F
        INNER JOIN sys.partition_range_values AS V ON V.function_id = F.function_id
        WHERE F.name = N'ByMonth' AND DATEADD(MONTH, 1, CONVERT(date, V.value)) <= @Before
        ORDER BY CONVERT(date, V.value);
        IF @Boundary IS NULL
            BREAK;
        BEGIN TRANSACTION;
        TRUNCATE TABLE fact.Sale WITH (PARTITIONS (1 TO 2));
        ALTER PARTITION FUNCTION ByMonth() MERGE RANGE (@Boundary);
        COMMIT TRANSACTION;
    END;
END;
