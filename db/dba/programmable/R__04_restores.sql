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
-- The log backup that continues from a place in the log. One that ends right there has nothing new. It still counts if
-- it was taken later than what has been restored already, because it proves that nothing happened until then.
CREATE OR ALTER FUNCTION bak.NextLog (@DatabaseName sysname, @Lsn numeric(25, 0), @ForkId uniqueidentifier, @After datetime2(3))
RETURNS TABLE
AS
RETURN
(
    SELECT TOP (1) Url, LastLsn, ForkId, StartedAt, CompleteUntil, DataBytes
    FROM bak.StoredFile
    WHERE DatabaseName = @DatabaseName AND BackupType = 'L' AND FirstLsn <= @Lsn
        AND (LastLsn > @Lsn OR (LastLsn = @Lsn AND CompleteUntil > @After))
        -- The first log backup after a restore begins on the old fork and ends on the new one. It continues what was
        -- before the split, and just as well a full backup that was taken right after it.
        AND ((FirstForkId = @ForkId AND @Lsn <= COALESCE(ForkPointLsn, LastLsn))
            OR (ForkId = @ForkId AND @Lsn >= COALESCE(ForkPointLsn, FirstLsn)))
    ORDER BY StartedAt
);
GO
-- The backups that lead to a moment, in the order in which they are restored: the last full one from before it, and
-- every log from there on until the first that has the moment in it. It works with the headers that are there, so
-- bak.ReadHeaders comes first.
CREATE OR ALTER FUNCTION bak.Chain (@DatabaseName sysname, @StopAt datetime2(3))
RETURNS @Step TABLE
(
    StepNo        int IDENTITY   NOT NULL PRIMARY KEY,
    Url           nvarchar(400)  NOT NULL,
    BackupType    char(1)        NOT NULL,
    StartedAt     datetime2(3)   NOT NULL,
    CompleteUntil datetime2(3)   NULL,
    DataBytes     bigint         NOT NULL
)
AS
BEGIN
    DECLARE @Until datetime2(3) = COALESCE(@StopAt, '99991231'), @Url nvarchar(400), @Lsn numeric(25, 0), @ForkId uniqueidentifier;
    DECLARE @StartedAt datetime2(3), @CompleteUntil datetime2(3), @Bytes bigint;

    -- A header's times have whole seconds, so one more is on the safe side.
    SELECT TOP (1) @Url = Url, @Lsn = LastLsn, @ForkId = ForkId, @StartedAt = StartedAt, @Bytes = DataBytes
    FROM bak.StoredFile
    WHERE DatabaseName = @DatabaseName AND BackupType = 'D' AND FirstLsn IS NOT NULL
        AND DATEADD(SECOND, 1, FinishedAt) <= @Until
    ORDER BY StartedAt DESC;
    IF @Url IS NULL
        RETURN;
    INSERT INTO @Step (Url, BackupType, StartedAt, DataBytes) VALUES (@Url, 'D', @StartedAt, @Bytes);

    WHILE COALESCE(@CompleteUntil, '19000101') < @Until
    BEGIN
        SELECT
            @Url = N.Url, @Lsn = N.LastLsn, @ForkId = N.ForkId, @StartedAt = N.StartedAt, @CompleteUntil = N.CompleteUntil,
            @Bytes = N.DataBytes
        FROM bak.NextLog(@DatabaseName, @Lsn, @ForkId, COALESCE(@CompleteUntil, @StartedAt)) AS N;
        IF @@ROWCOUNT = 0
            BREAK;
        INSERT INTO @Step (Url, BackupType, StartedAt, CompleteUntil, DataBytes) VALUES (@Url, 'L', @StartedAt, @CompleteUntil, @Bytes);
    END;
    RETURN;
END;
GO
-- Follows the log backups of every database from its last full backup to the newest one. A log backup that somebody
-- took by hand, to a disk that nobody else knows of, takes a piece out of the chain, and no moment after it can be
-- restored until there is a new full backup. This makes it known within minutes.
CREATE OR ALTER PROCEDURE bak.CheckChains
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @RunId bigint, @Newest datetime2(3), @Reached datetime2(3), @Lsn numeric(25, 0);
    DECLARE @Detail nvarchar(2048), @Broken nvarchar(2048);

    DECLARE Logged CURSOR LOCAL STATIC FOR
        SELECT P.DatabaseName
        FROM bak.Policy AS P
        WHERE P.LogEveryMin IS NOT NULL AND EXISTS (SELECT 1 FROM bak.StoredFile AS S WHERE S.DatabaseName = P.DatabaseName)
        ORDER BY P.DatabaseName;
    OPEN Logged;
    FETCH NEXT FROM Logged INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC ops.StartRun @Task = N'backup chain', @DatabaseName = @Name, @RunId = @RunId OUTPUT;
        BEGIN TRY
            EXEC bak.ReadHeaders @DatabaseName = @Name;
            SELECT @Reached = MAX(F.StartedAt), @Lsn = MAX(F.LastLsn)
            FROM bak.Chain(@Name, NULL) AS C
            INNER JOIN bak.StoredFile AS F ON F.Url = C.Url COLLATE Latin1_General_100_BIN2;
            -- A replica that is behind makes log backups with nothing in them that the chain lacks. Those do not count.
            SELECT @Newest = MAX(StartedAt)
            FROM bak.StoredFile
            WHERE DatabaseName = @Name AND BackupType = 'L' AND (LastLsn IS NULL OR LastLsn > @Lsn);
            IF @Reached IS NULL
                THROW 55056, 'There are log backups and no readable full backup to begin with.', 1;
            IF @Reached < @Newest
            BEGIN;
                SET @Detail = CONCAT(N'The log backup after ', CONVERT(nvarchar(23), @Reached, 121),
                    N' is missing, and nothing after it can be restored. A full backup starts a new chain.');
                THROW 55055, @Detail, 1;
            END;
            SET @Detail = CONCAT(N'whole up to ', CONVERT(nvarchar(23), @Reached, 121));
            EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
        END TRY
        BEGIN CATCH
            SET @Detail = ops.CaughtError();
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
            SET @Broken = LEFT(CONCAT(@Broken + N' ', @Name, N': ', @Detail), 1900);
        END CATCH;
        FETCH NEXT FROM Logged INTO @Name;
    END;
    IF @Broken IS NOT NULL
    BEGIN;
        SET @Broken = CONCAT(N'The chain is broken. ', @Broken);
        THROW 55055, @Broken, 1;
    END;
END;
GO
-- The job and a person get in each other's way at the same copy. The lock belongs to the session, which can take it more
-- than once and has to give it back as often. When the session ends, so does the lock.
CREATE OR ALTER PROCEDURE bak.LockCopy
    @CopyName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Lock int;

    EXEC @Lock = sys.sp_getapplock @Resource = @CopyName, @LockMode = 'Exclusive', @LockOwner = 'Session', @LockTimeout = 120000;
    IF @Lock < 0
        THROW 55057, 'Somebody else has been working on this copy for two minutes. See sys.dm_exec_requests.', 1;
END;
GO
CREATE OR ALTER PROCEDURE bak.UnlockCopy
    @CopyName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    -- Whoever did not get it has nothing to give back, and sp_releaseapplock would call that an error.
    IF APPLOCK_MODE(N'public', @CopyName, N'Session') <> N'NoLock'
        EXEC sys.sp_releaseapplock @Resource = @CopyName, @LockOwner = 'Session';
END;
GO
-- A log can only be restored while nobody is in the copy.
CREATE OR ALTER PROCEDURE bak.DisconnectReaders
    @CopyName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Sql nvarchar(max);

    SELECT @Sql = STRING_AGG(CONVERT(nvarchar(max), CONCAT(N'KILL ', session_id, N';')), N' ')
    FROM sys.dm_exec_sessions
    WHERE database_id = DB_ID(@CopyName) AND is_user_process = 1 AND session_id <> @@SPID;
    IF @Sql IS NOT NULL
        EXEC sys.sp_executesql @Sql;
END;
GO
CREATE OR ALTER PROCEDURE bak.DropCopy
    @CopyName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Sql nvarchar(max), @DeleteFiles nvarchar(max);

    IF NOT EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = @CopyName)
        THROW 55043, 'That is not a copy that was made here. It is not touched.', 1;

    EXEC bak.LockCopy @CopyName;
    BEGIN TRY
        EXEC bak.DisconnectReaders @CopyName;
        -- A copy on standby says that it is published if its source is, and SQL Server refuses to drop what is published
        -- (error 3724). Finishing the restore takes the mark away.
        IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @CopyName AND is_published = 1 AND is_in_standby = 1)
        BEGIN
            SET @Sql = N'RESTORE DATABASE ' + QUOTENAME(@CopyName) + N' WITH RECOVERY;';
            EXEC sys.sp_executesql @Sql;
        END;
        IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @CopyName AND state = 0 AND is_in_standby = 0)
        BEGIN
            SET @Sql = N'ALTER DATABASE ' + QUOTENAME(@CopyName) + N' SET SINGLE_USER WITH ROLLBACK IMMEDIATE;';
            EXEC sys.sp_executesql @Sql;
        END;
        IF DB_ID(@CopyName) IS NOT NULL
        BEGIN
            SELECT @DeleteFiles = STRING_AGG(
                CONVERT(nvarchar(max), CONCAT(N'EXEC master.sys.xp_delete_files ', QUOTENAME(physical_name, ''''), N';')), N' ')
            FROM sys.master_files WHERE database_id = DB_ID(@CopyName);
            SET @Sql = N'DROP DATABASE ' + QUOTENAME(@CopyName) + N';';
            EXEC sys.sp_executesql @Sql;
            -- Of a database whose restore was cut short SQL Server leaves the files, and they are as large as the source.
            EXEC sys.sp_executesql @DeleteFiles;
        END;
        DELETE FROM bak.Copy WHERE CopyName = @CopyName;
        EXEC bak.UnlockCopy @CopyName;
    END TRY
    BEGIN CATCH
        EXEC bak.UnlockCopy @CopyName;
        THROW;
    END CATCH;
END;
GO
-- Restores a database under another name, as it was at a moment, or as far as the backups go. Of a delayed copy it
-- only restores the full backup, and in a way that lets more logs follow. bak.RollCopyForward brings those.
CREATE OR ALTER PROCEDURE bak.RestoreCopy
    @DatabaseName sysname,
    @CopyName     sysname,
    @StopAt       datetime2(3) = NULL,
    @Purpose      varchar(8) = 'manual'
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Message nvarchar(2048), @Url nvarchar(400), @Type char(1), @StepNo int, @LastStep int;
    DECLARE @StartedAt datetime2(3), @CompleteUntil datetime2(3), @Sql nvarchar(max), @Moves nvarchar(max), @End nvarchar(400);

    EXEC bak.LockCopy @CopyName;
    BEGIN TRY
        IF DB_ID(@CopyName) IS NOT NULL AND NOT EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = @CopyName)
            THROW 55044, 'There is a database of that name, and it is not a copy that was made here. It is not touched.', 1;
        IF @StopAt > DATEADD(SECOND, 1, SYSDATETIME())
            THROW 55045, 'That moment is still to come.', 1;

        EXEC bak.ReadHeaders @DatabaseName = @DatabaseName, @StopAt = @StopAt;
        SELECT StepNo, Url, BackupType, StartedAt, CompleteUntil INTO #Step FROM bak.Chain(@DatabaseName, @StopAt);
        IF @Purpose = 'delayed'
            DELETE FROM #Step WHERE StepNo > 1;
        SELECT @LastStep = MAX(StepNo), @StartedAt = MAX(StartedAt) FROM #Step;
        SELECT @CompleteUntil = MAX(CompleteUntil) FROM #Step WHERE CompleteUntil IS NOT NULL;
        IF @LastStep IS NULL
        BEGIN;
            SET @Message = CONCAT(N'There is no readable full backup of ', @DatabaseName, N' from before that moment.');
            THROW 55046, @Message, 1;
        END;
        -- Said now, and not after an hour of restoring.
        IF @Purpose <> 'delayed' AND COALESCE(@CompleteUntil, '19000101') < @StopAt
        BEGIN;
            SET @Message = CONCAT(
                N'The backups of ', @DatabaseName, N' lead to ', CONVERT(nvarchar(23), COALESCE(@CompleteUntil, @StartedAt), 121),
                N' and no further. The next log backup was not taken yet, or it is missing.');
            THROW 55047, @Message, 1;
        END;

        -- The files of a copy get names of their own. If there is such a file already, a copy that somebody has dropped by hand
        -- has left it, and REPLACE writes over it. (Not over one that a database uses: SQL Server refuses that.) A database
        -- that comes back under its own name gets its own files. If they are still there, a person has to look at them first.
        CREATE TABLE #File
        (
            LogicalName nvarchar(128), PhysicalName nvarchar(260), Type char(1), FileGroupName nvarchar(128),
            Size numeric(20, 0), MaxSize numeric(20, 0), FileId bigint, CreateLSN numeric(25, 0), DropLSN numeric(25, 0),
            UniqueId uniqueidentifier, ReadOnlyLSN numeric(25, 0), ReadWriteLSN numeric(25, 0), BackupSizeInBytes bigint,
            SourceBlockSize int, FileGroupId int, LogGroupGUID uniqueidentifier, DifferentialBaseLSN numeric(25, 0),
            DifferentialBaseGUID uniqueidentifier, IsReadOnly bit, IsPresent bit, TDEThumbprint varbinary(32),
            SnapshotUrl nvarchar(360)
        );
        SELECT @Url = Url FROM #Step WHERE StepNo = 1;
        INSERT INTO #File
        EXEC sys.sp_executesql N'RESTORE FILELISTONLY FROM URL = @Url;', N'@Url nvarchar(400)', @Url = @Url;
        SELECT @Moves = STRING_AGG(CONVERT(nvarchar(max), CONCAT(N', MOVE ', QUOTENAME(LogicalName, ''''), N' TO ', QUOTENAME(
            IIF(@CopyName = @DatabaseName, PhysicalName, CONCAT(N'/sql/', IIF(Type = 'L', N'log/', N'data/'), @CopyName, N'_', FileId,
                IIF(Type = 'L', N'.ldf', N'.mdf'))), ''''))), N'')
        FROM #File;

        IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = @CopyName)
            EXEC bak.DropCopy @CopyName = @CopyName;
        INSERT INTO bak.Copy (CopyName, SourceName, Purpose, ReachedAt)
        VALUES (@CopyName, @DatabaseName, @Purpose, COALESCE(IIF(@Purpose = 'delayed', @StartedAt, @StopAt), @CompleteUntil, @StartedAt));

        -- Every log is restored with the same wish: stop at the moment and open the database. A log that ends before the
        -- moment leaves the database waiting for the next one.
        SET @End = CASE
            WHEN @Purpose = 'delayed' THEN CONCAT(N'STANDBY = N''/sql/work/', @CopyName, N'.undo''')
            WHEN @StopAt IS NULL THEN N'NORECOVERY'
            ELSE CONCAT(N'RECOVERY, STOPAT = ''', CONVERT(nvarchar(23), @StopAt, 126), N'''')
        END;
        DECLARE Steps CURSOR LOCAL STATIC FOR SELECT StepNo, Url, BackupType FROM #Step ORDER BY StepNo;
        OPEN Steps;
        FETCH NEXT FROM Steps INTO @StepNo, @Url, @Type;
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SET @Sql = CONCAT(N'RESTORE ', IIF(@Type = 'D', N'DATABASE ', N'LOG '), QUOTENAME(@CopyName), N' FROM URL = @Url WITH ',
                IIF(@Type = 'D' AND @Purpose <> 'delayed', N'NORECOVERY', @End), N', CHECKSUM', IIF(@Type = 'D', @Moves, N''),
                IIF(@Type = 'D' AND @CopyName <> @DatabaseName, N', REPLACE', N''), N';');
            EXEC sys.sp_executesql @Sql, N'@Url nvarchar(400)', @Url = @Url;
            IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @CopyName AND state = 0)
                BREAK;
            FETCH NEXT FROM Steps INTO @StepNo, @Url, @Type;
        END;

        -- Still waiting: nothing was asked for but the end, or nothing has happened between the moment and the end of the
        -- last log. That log is known to be complete, so this is the state at the moment.
        IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @CopyName AND state = 1)
        BEGIN
            SET @Sql = N'RESTORE DATABASE ' + QUOTENAME(@CopyName) + N' WITH RECOVERY;';
            EXEC sys.sp_executesql @Sql;
        END;
        EXEC bak.UnlockCopy @CopyName;
    END TRY
    BEGIN CATCH
        EXEC bak.UnlockCopy @CopyName;
        THROW;
    END CATCH;
END;
GO
-- Brings a database back that is gone, under its own name and as far as the backups go. Returns how far that was.
CREATE OR ALTER PROCEDURE bak.RestoreLost
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    IF DB_ID(@DatabaseName) IS NOT NULL
        THROW 55058, 'There is a database of that name. To see its past, restore it under another one with bak.RestoreCopy.', 1;

    EXEC bak.RestoreCopy @DatabaseName = @DatabaseName, @CopyName = @DatabaseName;
    -- From now on it is not a copy but the database, and bak.DropCopy must not drop it.
    DELETE FROM bak.Copy OUTPUT deleted.ReachedAt WHERE CopyName = @DatabaseName;
    EXEC cfg.Apply;
END;
GO
