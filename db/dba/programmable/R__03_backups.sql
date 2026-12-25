-- Where the backups go. NULL on a server that has no store yet.
CREATE OR ALTER FUNCTION bak.StoreUrl ()
RETURNS nvarchar(200)
AS
BEGIN
    RETURN (SELECT Url FROM bak.Store);
END;
GO
-- Waits until this replica has repeated everything that it had received when it was asked, and says up to when a log
-- backup that starts now is complete.
--
-- On a secondary a log backup ends where that replica has got to with repeating the log. That is up to two seconds
-- behind what the primary has confirmed to its users, so without the wait the last of their work would be missing,
-- and a restore would not say a word about it.
CREATE OR ALTER PROCEDURE bak.WaitForRedo
    @DatabaseName  sysname,
    @CompleteUntil datetime2(3) OUTPUT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @AskedAt datetime2(3) = SYSDATETIME(), @Received numeric(25, 0), @LastCommitAt datetime2(3), @IsComplete bit = 0;

    SELECT @Received = last_hardened_lsn
    FROM sys.dm_hadr_database_replica_states
    WHERE database_id = DB_ID(@DatabaseName) AND is_local = 1 AND is_primary_replica = 0;
    IF @@ROWCOUNT = 0
    BEGIN
        -- The primary, or a database that is not in the group. What is confirmed here is in the log here.
        SET @CompleteUntil = @AskedAt;
        RETURN;
    END;

    WHILE @IsComplete = 0 AND SYSDATETIME() < DATEADD(SECOND, 10, @AskedAt)
    BEGIN
        SELECT
            @LastCommitAt = last_commit_time,
            -- Only a synchronized replica has everything that the primary has confirmed.
            @IsComplete = IIF(synchronization_state = 2 AND (redo_queue_size = 0 OR last_redone_lsn >= @Received), 1, 0)
        FROM sys.dm_hadr_database_replica_states
        WHERE database_id = DB_ID(@DatabaseName) AND is_local = 1;
        IF @IsComplete = 0
            WAITFOR DELAY '00:00:00.200';
    END;

    -- A replica that is too far behind has at least everything up to the last transaction that it repeated.
    SET @CompleteUntil = IIF(@IsComplete = 1, @AskedAt, @LastCommitAt);
END;
GO
-- Backs up every database of bak.Policy that this server is responsible for right now, if a backup of it is due.
--
-- While the primary is gone a log backup on a secondary fails, because it needs the primary's word for where the log
-- ends. It stays due, so whichever server is preferred after the failover makes it at the job's next turn.
--
-- In the group that is one of the secondaries, so that the primary only has to serve its users. A full backup on a
-- secondary has to be COPY_ONLY, which is enough to restore from. The log backups of all three replicas form one
-- chain, whoever makes them, so a failover between two of them does not break it.
CREATE OR ALTER PROCEDURE bak.BackupDatabases
    @Type         varchar(4),
    @DatabaseName sysname = NULL,   -- only this one, now, on this server
    @StartChain   bit = 0           -- a full backup that is not COPY_ONLY, for a database that never had one
AS
BEGIN
    SET NOCOUNT ON;
    -- A backup that fails must not end the batch: the others still get theirs. And there is no TRY here on purpose.
    -- BACKUP sends two errors, the reason and "is terminating abnormally", and CATCH would only see the second.
    SET XACT_ABORT OFF;

    IF @Type NOT IN ('FULL', 'LOG')
        THROW 55031, '@Type is FULL or LOG.', 1;
    IF bak.StoreUrl() IS NULL
        THROW 55032, 'bak.Store is empty. cfg.Apply fills it, if this server has a credential for a store.', 1;
    IF @DatabaseName IS NOT NULL AND NOT EXISTS (SELECT 1 FROM bak.Policy WHERE DatabaseName = @DatabaseName)
        THROW 55033, 'That database is not in bak.Policy, so nobody has said how it is to be backed up.', 1;

    DECLARE @Name sysname, @Task nvarchar(60) = N'backup ' + LOWER(@Type), @RunId bigint, @Started datetime2(3);
    DECLARE @CompleteUntil datetime2(3), @Description nvarchar(255), @Url nvarchar(400), @Sql nvarchar(max);
    DECLARE @Error int, @Failed int = 0, @Message nvarchar(2048), @LockName nvarchar(255), @Lock int;

    DECLARE Due CURSOR LOCAL STATIC FOR
        SELECT P.DatabaseName
        FROM bak.Policy AS P
        INNER JOIN sys.databases AS D ON D.name = P.DatabaseName AND D.state = 0
        OUTER APPLY
        (
            SELECT MAX(B.backup_start_date) AS StartedAt
            FROM msdb.dbo.backupset AS B
            WHERE B.database_name = P.DatabaseName AND B.type = IIF(@Type = 'FULL', 'D', 'L')
                AND B.server_name = @@SERVERNAME
        ) AS LastOne
        WHERE P.DatabaseName = @DatabaseName
            OR (@DatabaseName IS NULL AND sys.fn_hadr_backup_is_preferred_replica(P.DatabaseName) = 1
                AND ((@Type = 'FULL' AND COALESCE(LastOne.StartedAt, '19000101') < DATEADD(MINUTE, 90 - 60 * P.FullEveryH, SYSDATETIME()))
                    -- A database in simple recovery has no log to back up. If it should have one, cfg.Drift says so.
                    OR (@Type = 'LOG' AND P.LogEveryMin IS NOT NULL AND D.recovery_model <> 3
                        AND COALESCE(LastOne.StartedAt, '19000101') < DATEADD(SECOND, 30 - 60 * P.LogEveryMin, SYSDATETIME()))));
    OPEN Due;
    FETCH NEXT FROM Due INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC ops.StartRun @Task = @Task, @DatabaseName = @Name, @RunId = @RunId OUTPUT;

        -- bak.ReadHeaders reads this again. A full backup needs no such promise: it is good for every moment after
        -- its end.
        SET @Description = N'';
        SET @Lock = -1;
        IF @Type = 'LOG'
        BEGIN
            -- Of two log backups of one database at the same moment SQL Server lets one fail: the job's, or that of
            -- somebody who makes one by hand. So the second waits for the first. After ten seconds it tries all the
            -- same, because a forgotten window that still has the lock must not be the end of all log backups.
            SET @LockName = CONCAT(N'log backup of ', @Name);
            EXEC @Lock = sys.sp_getapplock @Resource = @LockName, @LockMode = 'Exclusive', @LockOwner = 'Session', @LockTimeout = 10000;
            EXEC bak.WaitForRedo @DatabaseName = @Name, @CompleteUntil = @CompleteUntil OUTPUT;
            SET @Description = CONCAT(N'complete until ', CONVERT(nvarchar(23), @CompleteUntil, 126));
        END;

        -- The name says it all: a restore on an empty server has nothing else to go by.
        SET @Started = SYSDATETIME();
        SET @Url = CONCAT(bak.StoreUrl(), N'/', @Name, N'/', FORMAT(@Started, 'yyyyMMdd'), N'/', @Name, N'_',
            LOWER(@Type), N'_', FORMAT(@Started, 'yyyyMMddTHHmmssfff'), N'_', @@SERVERNAME, IIF(@Type = 'FULL', N'.bak', N'.trn'));
        SET @Sql = CONCAT(
            N'BACKUP ', IIF(@Type = 'FULL', N'DATABASE ', N'LOG '), QUOTENAME(@Name), N' TO URL = @Url WITH FORMAT, ',
            IIF(@Type = 'FULL' AND @StartChain = 0, N'COPY_ONLY, ', N''),
            N'DESCRIPTION = @Description, COMPRESSION, CHECKSUM, BLOCKSIZE = 65536, ',
            -- The store takes a file in up to 10,000 pieces. Pieces of 20 MB allow for 200 GB, of 5 MB for 50.
            N'MAXTRANSFERSIZE = ', IIF(@Type = 'FULL', N'20971520', N'5242880'),
            N', ENCRYPTION (ALGORITHM = AES_256, SERVER CERTIFICATE = backup_certificate);');
        EXEC @Error = sys.sp_executesql @Sql, N'@Url nvarchar(400), @Description nvarchar(255)', @Url = @Url, @Description = @Description;
        IF @Lock >= 0
            EXEC sys.sp_releaseapplock @Resource = @LockName, @LockOwner = 'Session';

        -- Reads the whole file back out of the store and checks every page. A log backup is proved soon enough, by the
        -- delayed copy that restores it.
        IF @Error = 0 AND @Type = 'FULL'
            EXEC @Error = sys.sp_executesql N'RESTORE VERIFYONLY FROM URL = @Url WITH CHECKSUM;', N'@Url nvarchar(400)', @Url = @Url;

        IF @Error = 0
            EXEC ops.FinishRun @RunId = @RunId, @Detail = @Url;
        ELSE
        BEGIN
            SET @Failed += 1;
            SET @Message = CONCAT(N'Error ', @Error, N'. The history of the Agent''s job has the reason. ', @Url);
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Message;
        END;
        FETCH NEXT FROM Due INTO @Name;
    END;

    IF @Failed > 0
    BEGIN;
        SET @Message = CONCAT(@Failed, N' of the backups failed. The reason is above.');
        THROW 55034, @Message, 1;
    END;
END;
