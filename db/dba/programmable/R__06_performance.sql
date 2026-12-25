-- SQL Server only counts since its start. To say what happened between 14:00 and 14:10 somebody has to have written
-- the counters down, and the job does it every minute.
CREATE OR ALTER PROCEDURE perf.TakeSnapshot
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @SnapshotId int;

    BEGIN TRANSACTION;
    INSERT INTO perf.Snapshot (ServerStart) SELECT sqlserver_start_time FROM sys.dm_os_sys_info;
    SET @SnapshotId = SCOPE_IDENTITY();

    INSERT INTO perf.Wait (SnapshotId, WaitType, WaitMs, SignalMs, Tasks)
    SELECT @SnapshotId, W.wait_type, W.wait_time_ms, W.signal_wait_time_ms, W.waiting_tasks_count
    FROM sys.dm_os_wait_stats AS W
    WHERE W.wait_time_ms > 0
        AND NOT EXISTS (SELECT 1 FROM perf.IdleWait AS I WHERE I.WaitType = W.wait_type COLLATE DATABASE_DEFAULT);

    INSERT INTO perf.FileUse (SnapshotId, DatabaseName, FileName, Reads, ReadBytes, ReadMs, Writes, WrittenBytes, WriteMs)
    SELECT
        @SnapshotId, DB_NAME(U.database_id), F.name, U.num_of_reads, U.num_of_bytes_read, U.io_stall_read_ms,
        U.num_of_writes, U.num_of_bytes_written, U.io_stall_write_ms
    FROM sys.dm_io_virtual_file_stats(NULL, NULL) AS U
    INNER JOIN sys.master_files AS F ON F.database_id = U.database_id AND F.file_id = U.file_id
    WHERE DB_NAME(U.database_id) IS NOT NULL;
    COMMIT TRANSACTION;
END;
GO
-- The two snapshots that enclose a period. None, if the server was restarted in between: its counters began again.
CREATE OR ALTER FUNCTION perf.Period (@From datetime2(0), @To datetime2(0))
RETURNS TABLE
AS
RETURN
(
    SELECT A.SnapshotId AS FirstId, B.SnapshotId AS LastId, DATEDIFF(SECOND, A.TakenAt, B.TakenAt) AS Seconds
    FROM (SELECT TOP (1) * FROM perf.Snapshot WHERE TakenAt >= @From ORDER BY TakenAt) AS A
    INNER JOIN (SELECT TOP (1) * FROM perf.Snapshot WHERE TakenAt <= @To ORDER BY TakenAt DESC) AS B
        ON B.ServerStart = A.ServerStart AND B.TakenAt > A.TakenAt
);
GO
-- More than a thousand kinds of wait, in words that say where to look next.
CREATE OR ALTER FUNCTION perf.WaitCategory (@WaitType nvarchar(60))
RETURNS TABLE
AS
RETURN
(
    SELECT
        CASE
            WHEN @WaitType LIKE N'LCK[_]%' THEN N'locks'
            WHEN @WaitType IN (N'SOS_SCHEDULER_YIELD', N'CXPACKET', N'CXCONSUMER', N'CXSYNC_PORT', N'THREADPOOL', N'BPSORT')
                THEN N'processor'
            WHEN @WaitType IN (N'WRITELOG', N'LOGBUFFER') THEN N'writing the log'
            WHEN @WaitType LIKE N'HADR[_]%' THEN N'the other replicas'
            WHEN @WaitType LIKE N'PAGEIOLATCH[_]%' OR @WaitType IN (N'IO_COMPLETION', N'ASYNC_IO_COMPLETION') THEN N'reading from disk'
            WHEN @WaitType LIKE N'PAGELATCH[_]%' THEN N'the same page in memory'
            WHEN @WaitType IN (N'RESOURCE_SEMAPHORE', N'RESOURCE_SEMAPHORE_QUERY_COMPILE', N'CMEMTHREAD') THEN N'memory'
            WHEN @WaitType IN (N'ASYNC_NETWORK_IO', N'OLEDB') THEN N'whoever asked'
            WHEN @WaitType LIKE N'BACKUP%' OR @WaitType LIKE N'PREEMPTIVE[_]HTTP%' THEN N'backups'
            ELSE N'other'
        END AS WaitedFor
);
GO
-- What the server waited for in a period (UTC). The first question about any "everything is slow".
CREATE OR ALTER FUNCTION perf.WaitsBetween (@From datetime2(0), @To datetime2(0))
RETURNS TABLE
AS
RETURN
(
    SELECT
        B.WaitType, C.WaitedFor,
        B.WaitMs - COALESCE(A.WaitMs, 0) AS WaitMs,
        B.SignalMs - COALESCE(A.SignalMs, 0) AS SignalMs,       -- ready to go on, and no core was free
        B.Tasks - COALESCE(A.Tasks, 0) AS Tasks,
        CONVERT(decimal(12, 1), 1.0 * (B.WaitMs - COALESCE(A.WaitMs, 0)) / NULLIF(B.Tasks - COALESCE(A.Tasks, 0), 0)) AS AverageMs,
        CONVERT(
            decimal(5, 1), 100.0 * (B.WaitMs - COALESCE(A.WaitMs, 0)) / NULLIF(SUM(B.WaitMs - COALESCE(A.WaitMs, 0)) OVER (), 0)
        ) AS SharePct,
        P.Seconds
    FROM perf.Period(@From, @To) AS P
    INNER JOIN perf.Wait AS B ON B.SnapshotId = P.LastId
    CROSS APPLY perf.WaitCategory(B.WaitType) AS C
    LEFT JOIN perf.Wait AS A ON A.SnapshotId = P.FirstId AND A.WaitType = B.WaitType
    WHERE B.WaitMs > COALESCE(A.WaitMs, 0)
);
GO
-- How much each file was used in a period (UTC), and how long its disk took for it.
CREATE OR ALTER FUNCTION perf.FileUseBetween (@From datetime2(0), @To datetime2(0))
RETURNS TABLE
AS
RETURN
(
    SELECT
        B.DatabaseName, B.FileName,
        B.Reads - COALESCE(A.Reads, 0) AS Reads,
        CONVERT(decimal(12, 1), (B.ReadBytes - COALESCE(A.ReadBytes, 0)) / 1048576.0) AS ReadMb,
        CONVERT(decimal(12, 1), 1.0 * (B.ReadMs - COALESCE(A.ReadMs, 0)) / NULLIF(B.Reads - COALESCE(A.Reads, 0), 0)) AS MsPerRead,
        B.Writes - COALESCE(A.Writes, 0) AS Writes,
        CONVERT(decimal(12, 1), (B.WrittenBytes - COALESCE(A.WrittenBytes, 0)) / 1048576.0) AS WrittenMb,
        CONVERT(decimal(12, 1), 1.0 * (B.WriteMs - COALESCE(A.WriteMs, 0)) / NULLIF(B.Writes - COALESCE(A.Writes, 0), 0)) AS MsPerWrite,
        P.Seconds
    FROM perf.Period(@From, @To) AS P
    INNER JOIN perf.FileUse AS B ON B.SnapshotId = P.LastId
    LEFT JOIN perf.FileUse AS A ON A.SnapshotId = P.FirstId AND A.DatabaseName = B.DatabaseName AND A.FileName = B.FileName
);
GO
-- Writes down three things in a file next to the error log, where they survive a restart: who waited for a lock
-- longer than the threshold in cfg.InstanceSetting and for whom, every deadlock, and every statement that took
-- longer than five seconds, with its parameters.
CREATE OR ALTER PROCEDURE perf.EnsureEventSession
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Path nvarchar(260), @Sql nvarchar(max), @Definition binary(32);

    SET @Path = CONVERT(nvarchar(260), SERVERPROPERTY('ErrorLogFileName'));
    SET @Path = LEFT(@Path, LEN(@Path) - CHARINDEX(N'/', REVERSE(@Path)) + 1) + N'dba_incidents.xel';
    -- The Agent's jobs take as long as they take, and the cluster's own question about the server's health takes five
    -- seconds every time.
    SET @Sql = N'
        CREATE EVENT SESSION dba_incidents ON SERVER
        ADD EVENT sqlserver.blocked_process_report,
        ADD EVENT sqlserver.xml_deadlock_report,
        ADD EVENT sqlserver.rpc_completed (
            ACTION (sqlserver.database_name, sqlserver.client_app_name, sqlserver.client_hostname, sqlserver.server_principal_name)
            WHERE duration > 5000000 AND sqlserver.server_principal_name <> N''cluster_agent''
                AND NOT sqlserver.like_i_sql_unicode_string(sqlserver.client_app_name, N''SQLAgent%'')),
        ADD EVENT sqlserver.sql_batch_completed (
            ACTION (sqlserver.database_name, sqlserver.client_app_name, sqlserver.client_hostname, sqlserver.server_principal_name)
            WHERE duration > 5000000 AND sqlserver.server_principal_name <> N''cluster_agent''
                AND NOT sqlserver.like_i_sql_unicode_string(sqlserver.client_app_name, N''SQLAgent%''))
        ADD TARGET package0.event_file (SET filename = N''' + @Path + N''', max_file_size = 20, max_rollover_files = 5)
        WITH (STARTUP_STATE = ON, MAX_DISPATCH_LATENCY = 5 SECONDS, EVENT_RETENTION_MODE = ALLOW_SINGLE_EVENT_LOSS);';
    SET @Definition = HASHBYTES('SHA2_256', @Sql);

    IF EXISTS (SELECT 1 FROM sys.server_event_sessions WHERE name = N'dba_incidents')
        AND NOT EXISTS (SELECT 1 FROM cfg.Installed WHERE Name = N'dba_incidents' AND Definition = @Definition)
        EXEC sys.sp_executesql N'DROP EVENT SESSION dba_incidents ON SERVER;';
    IF NOT EXISTS (SELECT 1 FROM sys.server_event_sessions WHERE name = N'dba_incidents')
    BEGIN
        EXEC sys.sp_executesql @Sql;
        DELETE FROM cfg.Installed WHERE Name = N'dba_incidents';
        INSERT INTO cfg.Installed (Name, Definition) VALUES (N'dba_incidents', @Definition);
        PRINT N'changed: made the event session dba_incidents';
    END;
    IF NOT EXISTS (SELECT 1 FROM sys.dm_xe_sessions WHERE name = N'dba_incidents')
        EXEC sys.sp_executesql N'ALTER EVENT SESSION dba_incidents ON SERVER STATE = START;';
END;
GO
-- What the event session has written down since a moment (UTC), in words. For a wait or a deadlock the statement is the
-- one that waited, or was given up, and the other one is whoever it was waiting for.
CREATE OR ALTER PROCEDURE perf.ShowIncidents
    @Since datetime2(0) = NULL,     -- NULL: the last hour
    @Kind  varchar(10) = NULL       -- 'blocked', 'deadlock' or 'slow'; NULL: all of them
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @From datetime2(0) = COALESCE(@Since, DATEADD(HOUR, -1, SYSUTCDATETIME())), @Path nvarchar(260);

    SET @Path = CONVERT(nvarchar(260), SERVERPROPERTY('ErrorLogFileName'));
    SET @Path = LEFT(@Path, LEN(@Path) - CHARINDEX(N'/', REVERSE(@Path)) + 1) + N'dba_incidents*.xel';

    SELECT
        CONVERT(datetime2(3), E.timestamp_utc) AS HappenedAt,
        CASE E.object_name
            WHEN N'blocked_process_report' THEN 'blocked' WHEN N'xml_deadlock_report' THEN 'deadlock' ELSE 'slow'
        END AS Kind,
        TRY_CONVERT(xml, E.event_data) AS Data
    INTO #Event
    FROM sys.fn_xe_file_target_read_file(@Path, NULL, NULL, NULL) AS E
    -- Without the conversion the function returns no rows at all.
    WHERE CONVERT(datetime2(7), E.timestamp_utc) >= @From;

    SELECT I.HappenedAt, I.Kind, I.DatabaseName, I.WaitedMs, I.Statement, I.Program, I.OtherStatement, I.OtherProgram, I.OtherState
    FROM
    (
        SELECT
            E.HappenedAt, E.Kind, DB_NAME(P.X.value('(blocked-process/process/@currentdb)[1]', 'int')) AS DatabaseName,
            E.Data.value('(event/data[@name="duration"]/value)[1]', 'bigint') / 1000 AS WaitedMs,
            TRIM(NCHAR(10) + NCHAR(13) + N' ' FROM P.X.value('(blocked-process/process/inputbuf)[1]', 'nvarchar(2000)')) AS Statement,
            P.X.value('(blocked-process/process/@clientapp)[1]', 'nvarchar(128)') AS Program,
            TRIM(NCHAR(10) + NCHAR(13) + N' ' FROM P.X.value('(blocking-process/process/inputbuf)[1]', 'nvarchar(2000)')) AS OtherStatement,
            P.X.value('(blocking-process/process/@clientapp)[1]', 'nvarchar(128)') AS OtherProgram,
            -- "sleeping" with a transaction open: a program that began something and forgot about it.
            P.X.value('(blocking-process/process/@status)[1]', 'nvarchar(30)') AS OtherState
        FROM #Event AS E
        CROSS APPLY E.Data.nodes('event/data[@name="blocked_process"]/value/blocked-process-report') AS P(X)
        -- In every failover sessions of SQL Server itself wait for each other. There is nobody to call about that.
        WHERE E.Kind = 'blocked' AND P.X.exist('*/process[@status != "background"]') = 1
        UNION ALL
        SELECT
            E.HappenedAt, E.Kind, DB_NAME(V.X.value('@currentdb', 'int')), V.X.value('@waittime', 'bigint'),
            TRIM(NCHAR(10) + NCHAR(13) + N' ' FROM V.X.value('(inputbuf)[1]', 'nvarchar(2000)')), V.X.value('@clientapp', 'nvarchar(128)'),
            TRIM(NCHAR(10) + NCHAR(13) + N' ' FROM O.X.value('(inputbuf)[1]', 'nvarchar(2000)')),
            O.X.value('@clientapp', 'nvarchar(128)'), N'went on'
        FROM #Event AS E
        CROSS APPLY E.Data.nodes('event/data[@name="xml_report"]/value/deadlock') AS D(X)
        CROSS APPLY (SELECT D.X.value('(victim-list/victimProcess/@id)[1]', 'nvarchar(60)') AS Victim) AS W
        CROSS APPLY D.X.nodes('process-list/process[@id = sql:column("W.Victim")]') AS V(X)
        OUTER APPLY D.X.nodes('process-list/process[@id != sql:column("W.Victim")]') AS O(X)
        WHERE E.Kind = 'deadlock'
        UNION ALL
        SELECT
            E.HappenedAt, E.Kind, E.Data.value('(event/action[@name="database_name"]/value)[1]', 'sysname'),
            E.Data.value('(event/data[@name="duration"]/value)[1]', 'bigint') / 1000,
            LEFT(COALESCE(E.Data.value('(event/data[@name="statement"]/value)[1]', 'nvarchar(max)'),
                E.Data.value('(event/data[@name="batch_text"]/value)[1]', 'nvarchar(max)')), 2000),
            E.Data.value('(event/action[@name="client_app_name"]/value)[1]', 'nvarchar(128)'), NULL, NULL, NULL
        FROM #Event AS E
        WHERE E.Kind = 'slow'
    ) AS I
    WHERE @Kind IS NULL OR I.Kind = @Kind
    ORDER BY I.HappenedAt DESC;
END;
GO
-- Who is waiting for whom at this moment. Level 0 is where to look: it waits for nobody, and everybody else for it.
CREATE OR ALTER VIEW perf.BlockingNow
AS
WITH Session AS
(
    SELECT
        -- The session of a request that waits is "running". The request itself says "suspended".
        S.session_id, COALESCE(R.blocking_session_id, 0) AS blocking_session_id, COALESCE(R.status, S.status) AS status,
        S.program_name, S.login_name, S.host_name,
        S.open_transaction_count, R.wait_type, R.wait_time, R.wait_resource,
        DB_NAME(COALESCE(R.database_id, S.database_id)) AS DatabaseName, S.last_request_end_time,
        COALESCE(R.sql_handle, C.most_recent_sql_handle) AS sql_handle
    FROM sys.dm_exec_sessions AS S
    LEFT JOIN sys.dm_exec_requests AS R ON R.session_id = S.session_id
    LEFT JOIN sys.dm_exec_connections AS C ON C.session_id = S.session_id AND C.net_transport <> N'Session'
),
Tree AS
(
    SELECT S.session_id, S.session_id AS HeadId, 0 AS Level
    FROM Session AS S
    WHERE S.blocking_session_id = 0 AND EXISTS (SELECT 1 FROM Session AS W WHERE W.blocking_session_id = S.session_id)
    UNION ALL
    SELECT S.session_id, T.HeadId, T.Level + 1
    FROM Tree AS T
    INNER JOIN Session AS S ON S.blocking_session_id = T.session_id AND S.session_id <> T.session_id
    WHERE T.Level < 20
)
SELECT
    T.HeadId, T.Level, S.session_id AS SessionId, S.DatabaseName, S.status AS State, S.wait_time AS WaitedMs, S.wait_type AS WaitType,
    S.wait_resource AS WaitedFor, S.open_transaction_count AS OpenTransactions,
    IIF(S.status = N'sleeping', DATEDIFF(SECOND, S.last_request_end_time, SYSDATETIME()), NULL) AS IdleS,
    S.login_name AS LoginName, S.host_name AS HostName, S.program_name AS Program, LEFT(Q.text, 1000) AS Statement
FROM Tree AS T
INNER JOIN Session AS S ON S.session_id = T.session_id
OUTER APPLY sys.dm_exec_sql_text(S.sql_handle) AS Q;
GO
-- The queries that cost a database most, out of its Query Store. @By: duration, cpu, reads, writes or executions.
CREATE OR ALTER PROCEDURE perf.ShowTopQueries
    @DatabaseName sysname,
    @By           varchar(10) = 'duration',
    @HoursBack    smallint = 24,
    @Top          smallint = 15
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql', @Order nvarchar(20);

    IF DB_ID(@DatabaseName) IS NULL
        THROW 55071, 'There is no database of that name.', 1;
    SET @Order = CASE @By WHEN 'duration' THEN N'TotalMs' WHEN 'cpu' THEN N'CpuMs' WHEN 'reads' THEN N'ReadPages'
        WHEN 'writes' THEN N'WrittenPages' WHEN 'executions' THEN N'Executions' END;
    IF @Order IS NULL
        THROW 55072, '@By is duration, cpu, reads, writes or executions.', 1;

    DECLARE @Sql nvarchar(max) = N'
        SELECT TOP (@Top)
            Q.query_id AS QueryId, SUM(S.count_executions) AS Executions,
            CONVERT(decimal(18, 1), SUM(S.avg_duration * S.count_executions) / 1000) AS TotalMs,
            CONVERT(decimal(18, 1), SUM(S.avg_duration * S.count_executions) / 1000 / SUM(S.count_executions)) AS AverageMs,
            CONVERT(decimal(18, 1), MAX(S.max_duration) / 1000.0) AS LongestMs,
            CONVERT(decimal(18, 1), SUM(S.avg_cpu_time * S.count_executions) / 1000) AS CpuMs,
            CONVERT(bigint, SUM(S.avg_logical_io_reads * S.count_executions)) AS ReadPages,
            CONVERT(bigint, SUM(S.avg_logical_io_writes * S.count_executions)) AS WrittenPages,
            COUNT(DISTINCT P.plan_id) AS Plans, OBJECT_NAME(Q.object_id) AS InProcedure, LEFT(T.query_sql_text, 1000) AS Statement
        FROM sys.query_store_runtime_stats AS S
        INNER JOIN sys.query_store_runtime_stats_interval AS I ON I.runtime_stats_interval_id = S.runtime_stats_interval_id
        INNER JOIN sys.query_store_plan AS P ON P.plan_id = S.plan_id
        INNER JOIN sys.query_store_query AS Q ON Q.query_id = P.query_id
        INNER JOIN sys.query_store_query_text AS T ON T.query_text_id = Q.query_text_id
        WHERE I.end_time >= DATEADD(HOUR, -@HoursBack, SYSUTCDATETIME()) AND Q.is_internal_query = 0
        GROUP BY Q.query_id, Q.object_id, T.query_sql_text
        ORDER BY ' + @Order + N' DESC;';
    EXEC @Execute @Sql, N'@Top smallint, @HoursBack smallint', @Top = @Top, @HoursBack = @HoursBack;
END;
GO
-- Queries that have become slower by a factor lately: their average before and after a moment, and whether they got
-- another plan. A new plan can be forced back to the old one with sp_query_store_force_plan, in the database itself.
CREATE OR ALTER PROCEDURE perf.ShowRegressedQueries
    @DatabaseName sysname,
    @Since        datetime2(0),             -- UTC: when it began to be slow
    @HoursBefore  smallint = 168,
    @Factor       decimal(5, 1) = 2
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    IF DB_ID(@DatabaseName) IS NULL
        THROW 55071, 'There is no database of that name.', 1;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql';
    EXEC @Execute N'
        WITH Used AS
        (
            SELECT
                P.query_id, S.plan_id, IIF(S.first_execution_time >= @Since, 1, 0) AS IsAfter, S.count_executions AS Executions,
                S.avg_cpu_time * S.count_executions AS Cpu, S.avg_duration * S.count_executions AS Duration,
                S.avg_logical_io_reads * S.count_executions AS Reads, S.last_execution_time
            FROM sys.query_store_runtime_stats AS S
            INNER JOIN sys.query_store_plan AS P ON P.plan_id = S.plan_id
            WHERE S.last_execution_time >= DATEADD(HOUR, -@HoursBefore, @Since)
        ),
        Compared AS
        (
            SELECT
                query_id,
                SUM(IIF(IsAfter = 0, Duration, 0)) / NULLIF(SUM(IIF(IsAfter = 0, Executions, 0)), 0) / 1000 AS BeforeMs,
                SUM(IIF(IsAfter = 1, Duration, 0)) / NULLIF(SUM(IIF(IsAfter = 1, Executions, 0)), 0) / 1000 AS AfterMs,
                SUM(IIF(IsAfter = 0, Reads, 0)) / NULLIF(SUM(IIF(IsAfter = 0, Executions, 0)), 0) AS BeforePages,
                SUM(IIF(IsAfter = 1, Reads, 0)) / NULLIF(SUM(IIF(IsAfter = 1, Executions, 0)), 0) AS AfterPages,
                SUM(IIF(IsAfter = 1, Executions, 0)) AS ExecutionsAfter,
                MAX(IIF(IsAfter = 0, plan_id, NULL)) AS PlanBefore, MAX(IIF(IsAfter = 1, plan_id, NULL)) AS PlanAfter
            FROM Used
            GROUP BY query_id
        )
        SELECT
            C.query_id AS QueryId, CONVERT(decimal(18, 1), C.BeforeMs) AS BeforeMs, CONVERT(decimal(18, 1), C.AfterMs) AS AfterMs,
            CONVERT(bigint, C.BeforePages) AS BeforePages, CONVERT(bigint, C.AfterPages) AS AfterPages, C.ExecutionsAfter,
            C.PlanBefore, C.PlanAfter, LEFT(T.query_sql_text, 1000) AS Statement
        FROM Compared AS C
        INNER JOIN sys.query_store_query AS Q ON Q.query_id = C.query_id
        INNER JOIN sys.query_store_query_text AS T ON T.query_text_id = Q.query_text_id
        WHERE C.AfterMs >= C.BeforeMs * @Factor AND C.AfterMs > 1
        ORDER BY (C.AfterMs - C.BeforeMs) * C.ExecutionsAfter DESC;',
        N'@Since datetime2(0), @HoursBefore smallint, @Factor decimal(5, 1)',
        @Since = @Since, @HoursBefore = @HoursBefore, @Factor = @Factor;
END;
GO
-- What the optimizer has missed, and which indexes nobody has read since the server started. Both are hints and not
-- orders: an index that is only used on the last day of a quarter looks unused on all others.
-- In a 1C database neither is for CREATE or DROP INDEX. There an index is a property of a field in the configuration.
CREATE OR ALTER PROCEDURE perf.ShowIndexAdvice
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    IF DB_ID(@DatabaseName) IS NULL
        THROW 55071, 'There is no database of that name.', 1;

    SELECT TOP (20)
        N'missing' AS Advice, OBJECT_NAME(D.object_id, D.database_id) AS TableName, NULL AS IndexName,
        CONCAT(D.equality_columns, N', ' + D.inequality_columns, N' include ' + D.included_columns) AS Columns,
        S.user_seeks + S.user_scans AS TimesWanted, CONVERT(decimal(5, 1), S.avg_user_impact) AS ExpectedGainPct, S.last_user_seek AS LastAt
    FROM sys.dm_db_missing_index_details AS D
    INNER JOIN sys.dm_db_missing_index_groups AS G ON G.index_handle = D.index_handle
    INNER JOIN sys.dm_db_missing_index_group_stats AS S ON S.group_handle = G.index_group_handle
    WHERE D.database_id = DB_ID(@DatabaseName)
    ORDER BY S.avg_total_user_cost * S.avg_user_impact * (S.user_seeks + S.user_scans) DESC;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql';
    EXEC @Execute N'
        SELECT TOP (20)
            N''never read'' AS Advice, OBJECT_NAME(I.object_id) AS TableName, I.name AS IndexName,
            COALESCE(U.user_updates, 0) AS TimesWritten, SUM(P.used_page_count) / 128 AS SizeMb,
            (SELECT sqlserver_start_time FROM sys.dm_os_sys_info) AS CountedSince
        FROM sys.indexes AS I
        INNER JOIN sys.dm_db_partition_stats AS P ON P.object_id = I.object_id AND P.index_id = I.index_id
        LEFT JOIN sys.dm_db_index_usage_stats AS U ON U.database_id = DB_ID() AND U.object_id = I.object_id AND U.index_id = I.index_id
        WHERE I.index_id > 1 AND I.is_unique = 0 AND OBJECTPROPERTY(I.object_id, ''IsUserTable'') = 1
            AND COALESCE(U.user_seeks, 0) + COALESCE(U.user_scans, 0) + COALESCE(U.user_lookups, 0) = 0
        GROUP BY I.object_id, I.name, U.user_updates
        ORDER BY SUM(P.used_page_count) DESC;';
END;
