-- Every task writes down when it began, how it ended and what it did. A row that is still 'running' long after its
-- task should have ended belongs to a server that went down meanwhile.
CREATE OR ALTER PROCEDURE ops.StartRun
    @Task         nvarchar(60),
    @DatabaseName sysname = NULL,
    @RunId        bigint OUTPUT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    INSERT INTO ops.Run (Task, DatabaseName) VALUES (@Task, @DatabaseName);
    SET @RunId = SCOPE_IDENTITY();
END;
GO
CREATE OR ALTER PROCEDURE ops.FinishRun
    @RunId  bigint,
    @Error  nvarchar(2048) = NULL,
    @Detail nvarchar(2048) = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE ops.Run
    SET FinishedAt = SYSUTCDATETIME(),
        Outcome = IIF(@Error IS NULL, 'succeeded', 'failed'),
        Detail = COALESCE(@Error, @Detail)
    WHERE RunId = @RunId;
END;
GO
-- What a CATCH block can write down about the error that it has caught. BACKUP and RESTORE send two or more, first the
-- reason and last "is terminating abnormally" (3013), and a CATCH block only sees the last. A bare THROW passes on all.
CREATE OR ALTER FUNCTION ops.CaughtError ()
RETURNS nvarchar(2048)
AS
BEGIN
    RETURN CONCAT(N'Error ', ERROR_NUMBER(), N': ', ERROR_MESSAGE(),
        IIF(ERROR_NUMBER() = 3013, N' The history of the Agent''s job has the reason.', N''));
END;
GO
-- PRIMARY or SECONDARY in the availability group, and ALONE for a database that is not in it.
CREATE OR ALTER FUNCTION ops.DatabaseRole (@DatabaseName sysname)
RETURNS varchar(10)
AS
BEGIN
    RETURN COALESCE(
        (
            SELECT CASE S.role WHEN 1 THEN 'PRIMARY' WHEN 2 THEN 'SECONDARY' ELSE 'RESOLVING' END
            FROM sys.databases AS D
            INNER JOIN sys.dm_hadr_availability_replica_states AS S
                ON S.replica_id = D.replica_id AND S.is_local = 1
            WHERE D.name = @DatabaseName
        ), 'ALONE');
END;
GO
-- Database files that no database here uses. A restore that was cut short leaves some, and so does a database that was
-- dropped while it was offline. But one that somebody has only detached looks the same.
CREATE OR ALTER VIEW ops.StrayFile
AS
SELECT F.full_filesystem_path AS Path, F.size_in_bytes / 1048576 AS SizeMb, F.last_write_time AS WrittenAt
FROM sys.dm_os_enumerate_filesystem(N'/sql', N'*') AS F
WHERE F.file_or_directory_name LIKE N'%.[mnl]df'
    AND NOT EXISTS (SELECT 1 FROM sys.master_files AS M WHERE M.physical_name = F.full_filesystem_path);
GO
-- Makes SQL Server Agent's jobs what ops.Job says, on every server the ones that belong there. The definition is
-- written into the job's description, so a job that was changed by hand is noticed and replaced.
CREATE OR ALTER PROCEDURE ops.EnsureJobs
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Kind varchar(8) = IIF(SERVERPROPERTY('IsHadrEnabled') = 1, 'replica', 'recovery');
    DECLARE @Owner sysname = SUSER_SNAME(0x01);
    DECLARE @Name sysname, @Command nvarchar(max), @Definition nvarchar(512);
    DECLARE @FreqType int, @FreqInterval int, @SubdayType int, @SubdayInterval int, @Recurrence int, @StartTime int;

    IF NOT EXISTS (SELECT 1 FROM msdb.dbo.syscategories WHERE name = N'dba' AND category_class = 1)
        EXEC msdb.dbo.sp_add_category @class = N'JOB', @type = N'LOCAL', @name = N'dba';

    SELECT
        J.JobName, J.Command, J.EveryMin, J.DailyAt, J.WeekDay,
        CONCAT(J.Reason, N' [', CONVERT(char(16), HASHBYTES('SHA2_256', CONCAT_WS(N'|',
            J.Command, J.EveryMin, J.DailyAt, J.WeekDay, J.Reason)), 2), N']') AS Definition
    INTO #Wanted
    FROM ops.Job AS J
    WHERE J.RunsOn IN ('all', @Kind);

    DECLARE Outdated CURSOR LOCAL STATIC FOR
        SELECT J.name
        FROM msdb.dbo.sysjobs AS J
        INNER JOIN msdb.dbo.syscategories AS C ON C.category_id = J.category_id AND C.name = N'dba'
        LEFT JOIN #Wanted AS W ON W.JobName = J.name AND W.Definition = J.description
        WHERE W.JobName IS NULL;
    OPEN Outdated;
    FETCH NEXT FROM Outdated INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC msdb.dbo.sp_delete_job @job_name = @Name;
        PRINT N'changed: removed the job ' + @Name;
        FETCH NEXT FROM Outdated INTO @Name;
    END;

    DECLARE Missing CURSOR LOCAL STATIC FOR
        SELECT
            W.JobName, W.Command, W.Definition,
            IIF(W.WeekDay IS NULL, 4, 8),                                   -- every day, or on days of the week
            IIF(W.WeekDay IS NULL, 1, POWER(2, W.WeekDay - 1)),
            IIF(W.EveryMin IS NULL, 1, 4), COALESCE(W.EveryMin, 0),         -- once at a time, or every n minutes
            IIF(W.WeekDay IS NULL, 0, 1),
            COALESCE(CONVERT(int, REPLACE(CONVERT(char(8), W.DailyAt, 108), ':', '')), 0)
        FROM #Wanted AS W
        WHERE NOT EXISTS (SELECT 1 FROM msdb.dbo.sysjobs AS J WHERE J.name = W.JobName);
    OPEN Missing;
    FETCH NEXT FROM Missing INTO @Name, @Command, @Definition, @FreqType, @FreqInterval, @SubdayType, @SubdayInterval,
        @Recurrence, @StartTime;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        BEGIN TRANSACTION;
        EXEC msdb.dbo.sp_add_job
            @job_name = @Name, @description = @Definition, @category_name = N'dba', @owner_login_name = @Owner;
        EXEC msdb.dbo.sp_add_jobstep
            @job_name = @Name, @step_name = N'run', @subsystem = N'TSQL', @database_name = N'dba', @command = @Command;
        EXEC msdb.dbo.sp_add_jobschedule
            @job_name = @Name, @name = @Name, @freq_type = @FreqType, @freq_interval = @FreqInterval,
            @freq_subday_type = @SubdayType, @freq_subday_interval = @SubdayInterval,
            @freq_recurrence_factor = @Recurrence, @active_start_time = @StartTime;
        EXEC msdb.dbo.sp_add_jobserver @job_name = @Name;
        COMMIT TRANSACTION;
        PRINT N'changed: added the job ' + @Name;
        FETCH NEXT FROM Missing INTO @Name, @Command, @Definition, @FreqType, @FreqInterval, @SubdayType,
            @SubdayInterval, @Recurrence, @StartTime;
    END;
END;
GO
-- Shortens every history that grows by itself, as cfg.Retention says.
CREATE OR ALTER PROCEDURE ops.PurgeHistory
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @RunId bigint, @Before datetime, @Deleted int = 1, @Runs int = 0, @Snapshots int = 0;
    DECLARE @Detail nvarchar(2048);

    EXEC ops.StartRun @Task = N'tidy up', @RunId = @RunId OUTPUT;
    BEGIN TRY
        SELECT @Before = DATEADD(DAY, -Days, SYSUTCDATETIME()) FROM cfg.Retention WHERE Name = N'runs';
        WHILE @Deleted > 0
        BEGIN
            DELETE TOP (5000) FROM ops.Run WHERE StartedAt < @Before;
            SET @Deleted = @@ROWCOUNT;
            SET @Runs += @Deleted;
        END;

        SET @Deleted = 1;
        SELECT @Before = DATEADD(DAY, -Days, SYSUTCDATETIME()) FROM cfg.Retention WHERE Name = N'performance';
        WHILE @Deleted > 0
        BEGIN
            DELETE TOP (200) FROM perf.Snapshot WHERE TakenAt < @Before;
            SET @Deleted = @@ROWCOUNT;
            SET @Snapshots += @Deleted;
        END;

        SELECT @Before = DATEADD(DAY, -Days, SYSUTCDATETIME()) FROM cfg.Retention WHERE Name = N'backup history';
        EXEC msdb.dbo.sp_delete_backuphistory @oldest_date = @Before;
        SELECT @Before = DATEADD(DAY, -Days, SYSUTCDATETIME()) FROM cfg.Retention WHERE Name = N'job history';
        EXEC msdb.dbo.sp_purge_jobhistory @oldest_date = @Before;

        SET @Detail = CONCAT(@Runs, N' runs, ', @Snapshots, N' snapshots');
        EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
    END TRY
    BEGIN CATCH
        SET @Detail = ERROR_MESSAGE();
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;
        EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        THROW;
    END CATCH;
END;
GO
-- For a program that reads from a replica and must not miss anything: returns when this replica shows everything that
-- the primary had confirmed when it was called. Fails if that takes too long.
CREATE OR ALTER PROCEDURE ops.WaitForReplica
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @AskedAt datetime2(3) = SYSDATETIME(), @CompleteUntil datetime2(3);

    EXEC bak.WaitForRedo @DatabaseName = @DatabaseName, @CompleteUntil = @CompleteUntil OUTPUT;
    IF @CompleteUntil IS NULL OR @CompleteUntil < @AskedAt
        THROW 55011, 'This replica does not have everything yet that the primary has confirmed. Try again, or read from the primary.', 1;
END;
GO
-- The newest attempt to give each replica its copy of a database. Only the primary knows. SQL Server gives up after a
-- while, and then nothing happens any more until somebody orders the copy again.
CREATE OR ALTER VIEW ops.ReplicaCopy
AS
SELECT ReplicaName, DatabaseName, StartedAt, FinishedAt, State, Reason, Attempts
FROM (
    SELECT
        R.replica_server_name AS ReplicaName, N.database_name AS DatabaseName, S.start_time AS StartedAt,
        S.completion_time AS FinishedAt, S.current_state AS State, S.failure_state_desc AS Reason, S.number_of_attempts AS Attempts,
        ROW_NUMBER() OVER (PARTITION BY S.ag_db_id, S.ag_remote_replica_id ORDER BY S.start_time DESC) AS Place
    FROM sys.dm_hadr_automatic_seeding AS S
    INNER JOIN sys.availability_replicas AS R ON R.replica_id = S.ag_remote_replica_id
    INNER JOIN sys.availability_databases_cluster AS N ON N.group_database_id = S.ag_db_id
) AS Attempt
WHERE Place = 1;
