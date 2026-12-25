-- Takes over the list of what is in the store. infra/ansible/roles/recovery/files/sync_backup_catalog.py makes it:
-- [{"key": "...", "size": 1, "database": "trade", "kind": "log", "server": "sql2", "started": "2026-12-24T01:02:03.456"}]
-- Files that are gone from the store go from here too.
CREATE OR ALTER PROCEDURE bak.SyncCatalog
    @Files nvarchar(max)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    IF ISJSON(@Files, ARRAY) <> 1
        THROW 55041, '@Files is not a JSON array.', 1;

    SELECT
        CONCAT(bak.StoreUrl(), N'/', F.[key]) COLLATE Latin1_General_100_BIN2 AS Url, F.size AS SizeBytes,
        F.[database] AS DatabaseName, IIF(F.kind = N'full', 'D', 'L') AS BackupType, F.[server] AS ServerName, F.started AS StartedAt
    INTO #Listed
    FROM OPENJSON(@Files)
        WITH ([key] nvarchar(300), size bigint, [database] sysname, kind nvarchar(4), [server] sysname, started datetime2(3)) AS F;

    -- An empty list means that the store was asked wrongly, far more often than that it is empty.
    IF NOT EXISTS (SELECT 1 FROM #Listed) AND EXISTS (SELECT 1 FROM bak.StoredFile)
        THROW 55042, 'The list is empty and the catalog is not. Nothing was changed.', 1;

    BEGIN TRANSACTION;
    DELETE FROM S
    FROM bak.StoredFile AS S
    WHERE NOT EXISTS (SELECT 1 FROM #Listed AS L WHERE L.Url = S.Url);

    INSERT INTO bak.StoredFile (Url, SizeBytes, DatabaseName, BackupType, ServerName, StartedAt)
    SELECT L.Url, L.SizeBytes, L.DatabaseName, L.BackupType, L.ServerName, L.StartedAt
    FROM #Listed AS L
    WHERE NOT EXISTS (SELECT 1 FROM bak.StoredFile AS S WHERE S.Url = L.Url);
    COMMIT TRANSACTION;
END;
GO
-- Reads the headers of the backups that a restore to a moment may need: the last two full ones from before it, and
-- the logs from the older of the two up to the first that has the moment in it.
CREATE OR ALTER PROCEDURE bak.ReadHeaders
    @DatabaseName sysname,
    @StopAt       datetime2(3) = NULL,
    @From         datetime2(3) = NULL   -- where a delayed copy stands, which can be before the last full backups
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    -- What RESTORE HEADERONLY returns in SQL Server 2022. INSERT ... EXEC wants every column, in this order.
    CREATE TABLE #Header
    (
        BackupName nvarchar(128), BackupDescription nvarchar(255), BackupType smallint, ExpirationDate datetime,
        Compressed bit, Position smallint, DeviceType tinyint, UserName nvarchar(128), ServerName nvarchar(128),
        DatabaseName nvarchar(128), DatabaseVersion int, DatabaseCreationDate datetime, BackupSize numeric(20, 0),
        FirstLSN numeric(25, 0), LastLSN numeric(25, 0), CheckpointLSN numeric(25, 0),
        DatabaseBackupLSN numeric(25, 0), BackupStartDate datetime, BackupFinishDate datetime, SortOrder smallint,
        CodePage smallint, UnicodeLocaleId int, UnicodeComparisonStyle int, CompatibilityLevel tinyint,
        SoftwareVendorId int, SoftwareVersionMajor int, SoftwareVersionMinor int, SoftwareVersionBuild int,
        MachineName nvarchar(128), Flags int, BindingID uniqueidentifier, RecoveryForkID uniqueidentifier,
        Collation nvarchar(128), FamilyGUID uniqueidentifier, HasBulkLoggedData bit, IsSnapshot bit, IsReadOnly bit,
        IsSingleUser bit, HasBackupChecksums bit, IsDamaged bit, BeginsLogChain bit, HasIncompleteMetaData bit,
        IsForceOffline bit, IsCopyOnly bit, FirstRecoveryForkID uniqueidentifier, ForkPointLSN numeric(25, 0),
        RecoveryModel nvarchar(60), DifferentialBaseLSN numeric(25, 0), DifferentialBaseGUID uniqueidentifier,
        BackupTypeDescription nvarchar(60), BackupSetGUID uniqueidentifier, CompressedBackupSize bigint,
        Containment tinyint, KeyAlgorithm nvarchar(32), EncryptorThumbprint varbinary(20), EncryptorType nvarchar(32),
        LastValidRestoreTime datetime, TimeZone nvarchar(32), CompressionAlgorithm nvarchar(32)
    );
    DECLARE @Until datetime2(3) = COALESCE(@StopAt, '99991231'), @FirstFull datetime2(3), @StartedAt datetime2(3);
    DECLARE @Url nvarchar(400), @Message nvarchar(2048);

    SELECT @FirstFull = MIN(F.StartedAt)
    FROM
    (
        SELECT TOP (2) StartedAt
        FROM bak.StoredFile
        WHERE DatabaseName = @DatabaseName AND BackupType = 'D' AND StartedAt <= @Until
        ORDER BY StartedAt DESC
    ) AS F;
    SET @FirstFull = LEAST(@FirstFull, @From);

    DECLARE Unread CURSOR LOCAL STATIC FOR
        SELECT Url, StartedAt
        FROM bak.StoredFile
        WHERE DatabaseName = @DatabaseName AND FirstLsn IS NULL AND StartedAt >= @FirstFull
            AND (BackupType = 'L' OR StartedAt <= @Until)
        ORDER BY StartedAt;
    OPEN Unread;
    FETCH NEXT FROM Unread INTO @Url, @StartedAt;
    WHILE @@FETCH_STATUS = 0 AND NOT EXISTS
    (
        SELECT 1
        FROM bak.StoredFile
        WHERE DatabaseName = @DatabaseName AND BackupType = 'L' AND CompleteUntil >= @Until AND StartedAt < @StartedAt
    )
    BEGIN
        TRUNCATE TABLE #Header;
        SET @Message = NULL;
        BEGIN TRY
            INSERT INTO #Header
            EXEC sys.sp_executesql N'RESTORE HEADERONLY FROM URL = @Url;', N'@Url nvarchar(400)', @Url = @Url;
        END TRY
        BEGIN CATCH
            -- If the restore needs this file, the chain ends there, and bak.RestoreCopy says so.
            SET @Message = ERROR_MESSAGE();
            RAISERROR (N'Not a readable backup: %s. %s', 0, 1, @Url, @Message) WITH NOWAIT;
        END CATCH;
        UPDATE S
        SET FinishedAt = H.BackupFinishDate, FirstLsn = H.FirstLSN, LastLsn = H.LastLSN, FirstForkId = H.FirstRecoveryForkID,
            ForkId = H.RecoveryForkID, ForkPointLsn = H.ForkPointLSN, DataBytes = H.BackupSize, ReadError = @Message,
            -- What bak.BackupDatabases has written into it.
            CompleteUntil = IIF(H.BackupDescription LIKE N'complete until %',
                TRY_CONVERT(datetime2(3), SUBSTRING(H.BackupDescription, 16, 23), 126), NULL)
        FROM bak.StoredFile AS S
        LEFT JOIN #Header AS H ON H.DatabaseName = S.DatabaseName
        WHERE S.Url = @Url;
        FETCH NEXT FROM Unread INTO @Url, @StartedAt;
    END;
END;
GO
