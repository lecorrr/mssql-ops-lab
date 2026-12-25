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
-- Brings a delayed copy up to a moment, or as near to it as the log backups in the store go. One that is held stops at
-- its moment, whoever asks for more, and even if that began before anybody held it.
CREATE OR ALTER PROCEDURE bak.RollCopyForward
    @CopyName sysname,
    @Until    datetime2(3)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @SourceName sysname, @ReachedAt datetime2(3), @Lsn numeric(25, 0), @ForkId uniqueidentifier, @Url nvarchar(400);
    DECLARE @LastLsn numeric(25, 0), @CompleteUntil datetime2(3), @Sql nvarchar(max), @Message nvarchar(2048);

    EXEC bak.LockCopy @CopyName;
    BEGIN TRY
        SELECT @SourceName = SourceName, @ReachedAt = ReachedAt, @Until = LEAST(HeldAt, @Until)
        FROM bak.Copy WHERE CopyName = @CopyName AND Purpose = 'delayed';
        IF @SourceName IS NULL OR DB_ID(@CopyName) IS NULL
            THROW 55048, 'There is no delayed copy of that name.', 1;

        EXEC bak.ReadHeaders @DatabaseName = @SourceName, @StopAt = @Until, @From = @ReachedAt;
        -- The copy itself knows best where it stands.
        SELECT @Lsn = redo_start_lsn, @ForkId = redo_start_fork_guid
        FROM sys.master_files WHERE database_id = DB_ID(@CopyName) AND file_id = 1;
        IF @Lsn IS NULL
            THROW 55059, 'The restore of this copy was cut short. bak.RollDelayedCopies makes a new one.', 1;
        WHILE @ReachedAt < @Until
        BEGIN
            SELECT @Url = N.Url, @LastLsn = N.LastLsn, @CompleteUntil = N.CompleteUntil
            FROM bak.NextLog(@SourceName, @Lsn, @ForkId, @ReachedAt) AS N;
            IF @@ROWCOUNT = 0
                BREAK;

            EXEC bak.DisconnectReaders @CopyName;
            SET @Sql = CONCAT(N'RESTORE LOG ', QUOTENAME(@CopyName), N' FROM URL = @Url WITH STANDBY = N''/sql/work/', @CopyName,
                N'.undo'', CHECKSUM, STOPAT = ''', CONVERT(nvarchar(23), @Until, 126), N''';');
            EXEC sys.sp_executesql @Sql, N'@Url nvarchar(400)', @Url = @Url;

            -- SQL Server only mentions in a message whether it has found the moment. The place where the copy waits
            -- for more says it too: before the end of the log it means that it has.
            SELECT @Lsn = redo_start_lsn, @ForkId = redo_start_fork_guid
            FROM sys.master_files WHERE database_id = DB_ID(@CopyName) AND file_id = 1;
            SET @ReachedAt = IIF(@Lsn < @LastLsn OR @CompleteUntil >= @Until, @Until, COALESCE(@CompleteUntil, @ReachedAt));
            UPDATE bak.Copy SET ReachedAt = @ReachedAt, @Until = LEAST(HeldAt, @Until) WHERE CopyName = @CopyName;
        END;

        -- "Later" goes by the time. The numbers say nothing here: a database that was made anew begins with low ones
        -- again, and the backups of the one before it stay in the store for some days.
        IF @ReachedAt < @Until AND EXISTS
        (
            SELECT 1
            FROM bak.StoredFile
            WHERE DatabaseName = @SourceName AND BackupType = 'L' AND StartedAt > @ReachedAt AND LastLsn <> @Lsn
        )
        BEGIN;
            SET @Message = CONCAT(N'The log backup of ', @SourceName, N' after ', CONVERT(nvarchar(23), @ReachedAt, 121),
                N' is missing. There are later ones, but none of them continues from there.');
            THROW 55055, @Message, 1;
        END;
        EXEC bak.UnlockCopy @CopyName;
    END TRY
    BEGIN CATCH
        EXEC bak.UnlockCopy @CopyName;
        THROW;
    END CATCH;
END;
GO
-- Stops a delayed copy at a moment, for somebody who is looking for rows that were lost after it. Nothing moves it past
-- that until bak.ReleaseDelayedCopy.
CREATE OR ALTER PROCEDURE bak.HoldDelayedCopy
    @DatabaseName sysname,
    @At           datetime2(3)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @CopyName sysname = @DatabaseName + N'_delayed', @ReachedAt datetime2(3), @HeldBefore datetime2(3), @Message nvarchar(2048);

    -- First of all, because the job may be moving it right now.
    UPDATE bak.Copy SET HeldAt = @At, @HeldBefore = HeldAt WHERE CopyName = @CopyName AND Purpose = 'delayed';
    IF @@ROWCOUNT = 0
        THROW 55048, 'There is no delayed copy of that database.', 1;

    EXEC bak.RollCopyForward @CopyName = @CopyName, @Until = @At;
    SELECT @ReachedAt = ReachedAt FROM bak.Copy WHERE CopyName = @CopyName;
    IF @ReachedAt > @At
    BEGIN;
        -- It may be held for somebody else, at a later moment.
        UPDATE bak.Copy SET HeldAt = @HeldBefore WHERE CopyName = @CopyName;
        SET @Message = CONCAT(N'The copy is at ', CONVERT(nvarchar(23), @ReachedAt, 121),
            N' already, and it cannot go back. Make another one with bak.RestoreCopy.');
        THROW 55050, @Message, 1;
    END;
    IF @ReachedAt < @At
    BEGIN;
        SET @Message = CONCAT(N'The copy waits at ', CONVERT(nvarchar(23), @ReachedAt, 121),
            N', because the next log backup is not in the store yet. Ask again in five minutes.');
        THROW 55049, @Message, 1;
    END;
END;
GO
CREATE OR ALTER PROCEDURE bak.ReleaseDelayedCopy
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE bak.Copy SET HeldAt = NULL WHERE CopyName = @DatabaseName + N'_delayed';
END;
GO
-- The job behind the delayed copies: makes those that are missing and moves the others on, first the one whose last turn
-- is longest ago. A copy that fails ends the run, because only a bare THROW passes on the reason. At the next run it
-- comes last, so it does not keep the others from moving.
CREATE OR ALTER PROCEDURE bak.RollDelayedCopies
    @DelayMin smallint = NULL       -- instead of what bak.Policy says
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @CopyName sysname, @Until datetime2(3), @RunId bigint, @Detail nvarchar(2048);

    DECLARE Delayed CURSOR LOCAL STATIC FOR
        SELECT P.DatabaseName, P.DatabaseName + N'_delayed', DATEADD(MINUTE, -COALESCE(@DelayMin, P.DelayMin), SYSDATETIME())
        FROM bak.Policy AS P
        OUTER APPLY
        (
            SELECT MAX(R.StartedAt) AS StartedAt
            FROM ops.Run AS R
            WHERE R.Task = N'delayed copy' AND R.DatabaseName = P.DatabaseName
        ) AS LastTurn
        WHERE P.DelayMin IS NOT NULL
            -- A new lab has no backup yet that is old enough.
            AND EXISTS
            (
                SELECT 1
                FROM bak.StoredFile AS S
                WHERE S.DatabaseName = P.DatabaseName AND S.BackupType = 'D'
                    AND S.StartedAt < DATEADD(MINUTE, -COALESCE(@DelayMin, P.DelayMin), SYSDATETIME())
            )
        ORDER BY LastTurn.StartedAt, P.DatabaseName;
    OPEN Delayed;
    FETCH NEXT FROM Delayed INTO @Name, @CopyName, @Until;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC ops.StartRun @Task = N'delayed copy', @DatabaseName = @Name, @RunId = @RunId OUTPUT;
        BEGIN TRY
            -- From the first look at the copy until it has arrived. A second run would find one that is still being
            -- restored, and take it for finished.
            EXEC bak.LockCopy @CopyName;
            -- If a restore was cut short, by a power cut for example, there is a database, but it does not know which log
            -- comes next. Nobody can finish that one.
            IF NOT EXISTS
            (
                SELECT 1 FROM sys.master_files WHERE database_id = DB_ID(@CopyName) AND file_id = 1 AND redo_start_lsn IS NOT NULL
            )
                EXEC bak.RestoreCopy @DatabaseName = @Name, @CopyName = @CopyName, @StopAt = @Until, @Purpose = 'delayed';
            EXEC bak.RollCopyForward @CopyName = @CopyName, @Until = @Until;
            SELECT @Detail = CONCAT(N'at ', CONVERT(nvarchar(23), ReachedAt, 121)) FROM bak.Copy WHERE CopyName = @CopyName;
            EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
            EXEC bak.UnlockCopy @CopyName;
        END TRY
        BEGIN CATCH
            SET @Detail = ops.CaughtError();
            -- A copy that cannot go on is of no more use as soon as there is a later full backup that is old enough, unless
            -- somebody is looking at it. The next run begins again from that backup.
            IF ERROR_NUMBER() = 55055 AND EXISTS
            (
                SELECT 1
                FROM bak.StoredFile AS S
                INNER JOIN bak.Copy AS C ON C.CopyName = @CopyName AND C.SourceName = S.DatabaseName AND C.ReachedAt < S.StartedAt
                WHERE S.BackupType = 'D' AND DATEADD(SECOND, 1, S.FinishedAt) <= @Until AND C.HeldAt IS NULL
            )
            BEGIN
                EXEC bak.DropCopy @CopyName = @CopyName;
                SET @Detail += N' The copy was dropped. The next run makes a new one.';
            END;
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
            EXEC bak.UnlockCopy @CopyName;
            THROW;
        END CATCH;
        FETCH NEXT FROM Delayed INTO @Name, @CopyName, @Until;
    END;
END;
GO
-- Restores a database to a moment chosen on the spot, makes sure that it is that moment, checks every page and drops
-- the copy. The times it takes are the only honest answer to "how long would a restore take".
CREATE OR ALTER PROCEDURE bak.RestoreDrill
    @DatabaseName sysname = NULL    -- NULL: the one whose last drill is longest ago
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @CopyName sysname, @From datetime2(3), @To datetime2(3), @AskedFor datetime2(3), @LastChangeAt datetime2(3);
    DECLARE @StartedAt datetime2(3) = SYSUTCDATETIME(), @Began datetime2(3), @RestoreMs int, @CheckMs int, @Damage int;
    DECLARE @RunId bigint, @Detail nvarchar(2048), @Sql nvarchar(max);

    IF @DatabaseName IS NULL
        SELECT TOP (1) @DatabaseName = P.DatabaseName
        FROM bak.Policy AS P
        OUTER APPLY (SELECT MAX(D.StartedAt) AS StartedAt FROM bak.Drill AS D WHERE D.DatabaseName = P.DatabaseName) AS LastOne
        WHERE P.LogEveryMin IS NOT NULL
        ORDER BY LastOne.StartedAt, P.DatabaseName;
    SET @CopyName = @DatabaseName + N'_drill';

    EXEC bak.LockCopy @CopyName;
    EXEC ops.StartRun @Task = N'restore drill', @DatabaseName = @DatabaseName, @RunId = @RunId OUTPUT;
    BEGIN TRY
        -- Some moment between the last full backup that has a log after it, and the end of the newest log.
        EXEC bak.ReadHeaders @DatabaseName = @DatabaseName;
        SELECT TOP (1) @From = DATEADD(SECOND, 1, F.FinishedAt), @To = L.CompleteUntil
        FROM bak.StoredFile AS F
        CROSS JOIN (
            SELECT MAX(CompleteUntil) AS CompleteUntil
            FROM bak.StoredFile
            WHERE DatabaseName = @DatabaseName AND BackupType = 'L' AND CompleteUntil IS NOT NULL
        ) AS L
        WHERE F.DatabaseName = @DatabaseName AND F.BackupType = 'D' AND DATEADD(SECOND, 1, F.FinishedAt) < L.CompleteUntil
        ORDER BY F.StartedAt DESC;
        IF @From IS NULL
            THROW 55051, 'There is no full backup with a log backup after it yet, so there is no moment to choose.', 1;
        SET @AskedFor = DATEADD(MILLISECOND, CONVERT(int, RAND(CHECKSUM(NEWID())) * DATEDIFF(MILLISECOND, @From, @To)), @From);

        SET @Began = SYSUTCDATETIME();
        EXEC bak.RestoreCopy @DatabaseName = @DatabaseName, @CopyName = @CopyName, @StopAt = @AskedFor, @Purpose = 'drill';
        SET @RestoreMs = DATEDIFF(MILLISECOND, @Began, SYSUTCDATETIME());

        -- The end of the last transaction in the copy's own log. After the moment would be wrong. Long before it can
        -- be right, if nothing happened, so it is written down for whoever reads the result.
        -- fn_dblog reads the log of the database that it is called from, whatever name is put before it.
        SET @Sql = QUOTENAME(@CopyName) + N'.sys.sp_executesql';
        EXEC @Sql
            N'SELECT @At = MAX(C.At)
            FROM sys.fn_dblog(NULL, NULL) AS L
            CROSS APPLY (SELECT TRY_CONVERT(datetime2(3), STUFF(L.[End Time], 20, 1, N''.''), 111) AS At) AS C
            WHERE L.Operation = N''LOP_COMMIT_XACT'' AND C.At < @Began;',
            N'@At datetime2(3) OUTPUT, @Began datetime2(3)', @At = @LastChangeAt OUTPUT, @Began = @Began;

        SET @Began = SYSUTCDATETIME();
        SET @Sql = N'DBCC CHECKDB (' + QUOTENAME(@CopyName, '''') + N') WITH NO_INFOMSGS;';
        EXEC @Damage = sys.sp_executesql @Sql;
        SET @CheckMs = DATEDIFF(MILLISECOND, @Began, SYSUTCDATETIME());
        IF @Damage <> 0
            THROW 55052, 'DBCC CHECKDB found damage in the copy. The job''s history lists it.', 1;
        IF @LastChangeAt > @AskedFor
            THROW 55053, 'The copy has transactions from after the moment that was asked for.', 1;
        -- Whole pages are not yet right books. In a 1C database the balances can be compared with the movements, and
        -- here it disturbs nobody.
        IF OBJECT_ID(QUOTENAME(@CopyName) + N'.dbo.Params') IS NOT NULL
            EXEC onec.CheckTotals @DatabaseName = @CopyName;
        EXEC bak.DropCopy @CopyName = @CopyName;

        -- A row is a result. Written any earlier, it would call a drill good that a power cut has stopped halfway.
        INSERT INTO bak.Drill (StartedAt, DatabaseName, AskedFor, LastChangeAt, Files, DataBytes, RestoreMs, CheckMs)
        SELECT @StartedAt, @DatabaseName, @AskedFor, @LastChangeAt, COUNT(*), SUM(DataBytes), @RestoreMs, @CheckMs
        FROM bak.Chain(@DatabaseName, @AskedFor);
        SET @Detail = CONCAT(N'asked for ', CONVERT(nvarchar(23), @AskedFor, 121), N', restored in ', @RestoreMs, N' ms');
        EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
        EXEC bak.UnlockCopy @CopyName;
    END TRY
    BEGIN CATCH
        SET @Detail = ops.CaughtError();
        IF @AskedFor IS NOT NULL
            INSERT INTO bak.Drill (StartedAt, DatabaseName, AskedFor, LastChangeAt, Error)
            VALUES (@StartedAt, @DatabaseName, @AskedFor, @LastChangeAt, @Detail);
        EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        IF EXISTS (SELECT 1 FROM bak.Copy WHERE CopyName = @CopyName)
            EXEC bak.DropCopy @CopyName = @CopyName;
        EXEC bak.UnlockCopy @CopyName;
        THROW;
    END CATCH;
END;
