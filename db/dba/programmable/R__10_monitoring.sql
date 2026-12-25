-- What Prometheus asks every server. The login that asks can read this schema and nothing else, so whatever is shown
-- on a dashboard is decided here. Each view gives numbers. What is too much is written beside the number where a
-- table of this database knows it, and otherwise in monitoring/prometheus/rules.
CREATE OR ALTER VIEW mon.Server
AS
SELECT
    DATEDIFF(SECOND, I.sqlserver_start_time, SYSDATETIME()) AS UptimeS,
    CONVERT(nvarchar(40), SERVERPROPERTY('ProductVersion')) AS Build,
    (SELECT COUNT(*) FROM cfg.Drift) AS Differences,
    (SELECT Value FROM sec.LoginChecksum) AS LoginChecksum
FROM sys.dm_os_sys_info AS I;
GO
-- Each server knows about itself, and the primary knows about all.
CREATE OR ALTER VIEW mon.Replica
AS
SELECT
    D.name AS DatabaseName, R.replica_server_name AS ReplicaName, S.is_local AS IsLocal, S.is_primary_replica AS IsPrimary,
    IIF(S.synchronization_state = 2, 1, 0) AS IsSynchronized, S.is_suspended AS IsSuspended,
    COALESCE(S.log_send_queue_size, 0) * 1024 AS NotSentBytes, COALESCE(S.redo_queue_size, 0) * 1024 AS NotAppliedBytes,
    COALESCE(S.secondary_lag_seconds, 0) AS BehindS
FROM sys.dm_hadr_database_replica_states AS S
INNER JOIN sys.availability_replicas AS R ON R.replica_id = S.replica_id
INNER JOIN sys.databases AS D ON D.group_database_id = S.group_database_id;
GO
-- How many secondaries have to have a change before it is confirmed. With 0 the primary promises what nobody else has.
CREATE OR ALTER VIEW mon.AvailabilityGroup
AS
SELECT name AS GroupName, required_synchronized_secondaries_to_commit AS SecondariesNeeded FROM sys.availability_groups;
GO
-- The Agent's jobs, and how long each may be without a success. That follows from its schedule.
CREATE OR ALTER VIEW mon.Job
AS
SELECT
    J.JobName,
    DATEDIFF(SECOND, COALESCE(S.LastSuccess, A.date_created), SYSDATETIME()) AS SinceSuccessS,
    CASE
        WHEN J.EveryMin IS NOT NULL THEN J.EveryMin * 180 + 120     -- three times in a row
        WHEN J.WeekDay IS NULL THEN 26 * 3600
        ELSE (7 * 24 + 2) * 3600
    END AS AllowedS,
    IIF(L.run_status = 0, 1, 0) AS LastFailed
FROM ops.Job AS J
INNER JOIN msdb.dbo.sysjobs AS A ON A.name = J.JobName
OUTER APPLY
(
    SELECT MAX(msdb.dbo.agent_datetime(H.run_date, H.run_time)) AS LastSuccess
    FROM msdb.dbo.sysjobhistory AS H
    WHERE H.job_id = A.job_id AND H.step_id = 0 AND H.run_status = 1
) AS S
OUTER APPLY
(
    SELECT TOP (1) H.run_status FROM msdb.dbo.sysjobhistory AS H
    WHERE H.job_id = A.job_id AND H.step_id = 0
    ORDER BY H.instance_id DESC
) AS L;
GO
-- The last time that each task did its work on each database.
CREATE OR ALTER VIEW mon.Task
AS
SELECT
    R.Task, COALESCE(R.DatabaseName, N'') AS DatabaseName,
    DATEDIFF(SECOND, MAX(IIF(R.Outcome = 'succeeded', R.FinishedAt, NULL)), SYSUTCDATETIME()) AS SinceSuccessS,
    MAX(IIF(R.Outcome = 'succeeded', DATEDIFF(MILLISECOND, R.StartedAt, R.FinishedAt), NULL)) / 1000.0 AS LongestS
FROM ops.Run AS R
GROUP BY R.Task, R.DatabaseName;
GO
-- The newest backups that are in the store. Not what a server says it has sent: that server may be the one in trouble.
-- A backup that was never taken counts from the year 2000, so that it is too old and not just missing. Of master and
-- the others that every server has for itself, the server that is worst off counts.
--
-- A log backup may be three minutes late: one for a failover, one until the job asks again, and one until the store's
-- list is read again.
CREATE OR ALTER VIEW mon.NewestBackup
AS
SELECT
    P.DatabaseName, T.BackupType,
    DATEDIFF(SECOND, COALESCE(IIF(P.OneEach = 1, MIN(N.StartedAt), MAX(N.StartedAt)), '20000101'), SYSUTCDATETIME()) AS AgeS,
    T.AllowedS, COALESCE(SUM(N.StoredBytes), 0) AS StoredBytes, COALESCE(SUM(N.Files), 0) AS Files
FROM bak.Policy AS P
CROSS APPLY (VALUES ('full', 'D', (P.FullEveryH + 2) * 3600), ('log', 'L', (P.LogEveryMin + 3) * 60)) AS T (BackupType, Letter, AllowedS)
LEFT JOIN
(
    SELECT F.DatabaseName, F.BackupType, F.ServerName, MAX(F.StartedAt) AS StartedAt, SUM(F.SizeBytes) AS StoredBytes, COUNT(*) AS Files
    FROM bak.StoredFile AS F
    GROUP BY F.DatabaseName, F.BackupType, F.ServerName
) AS N ON N.DatabaseName = P.DatabaseName AND N.BackupType = T.Letter
WHERE T.AllowedS IS NOT NULL
GROUP BY P.DatabaseName, P.OneEach, T.BackupType, T.AllowedS;
GO
CREATE OR ALTER VIEW mon.DelayedCopy
AS
SELECT
    C.SourceName AS DatabaseName, P.DelayMin * 60 AS WantedS, DATEDIFF(SECOND, C.ReachedAt, SYSUTCDATETIME()) AS BehindS,
    IIF(C.HeldAt IS NULL, 0, 1) AS IsHeld
FROM bak.Copy AS C
INNER JOIN bak.Policy AS P ON P.DatabaseName = C.SourceName
WHERE C.Purpose = 'delayed';
GO
CREATE OR ALTER VIEW mon.LastDrill
AS
SELECT D.DatabaseName, D.RestoreMs / 1000.0 AS RestoreS, D.CheckMs / 1000.0 AS CheckS, D.DataBytes, IIF(D.Error IS NULL, 1, 0) AS IsGood
FROM bak.Drill AS D
WHERE D.DrillId = (SELECT MAX(E.DrillId) FROM bak.Drill AS E WHERE E.DatabaseName = D.DatabaseName);
GO
CREATE OR ALTER VIEW mon.DatabaseFile
AS
SELECT
    D.name AS DatabaseName, F.name AS FileName, IIF(F.type = 1, 'log', 'data') AS Kind, CONVERT(bigint, F.size) * 8192 AS SizeBytes,
    U.num_of_reads AS Reads, U.num_of_bytes_read AS ReadBytes, U.io_stall_read_ms / 1000.0 AS ReadSeconds,
    U.num_of_writes AS Writes, U.num_of_bytes_written AS WrittenBytes, U.io_stall_write_ms / 1000.0 AS WriteSeconds
FROM sys.master_files AS F
INNER JOIN sys.databases AS D ON D.database_id = F.database_id
CROSS APPLY sys.dm_io_virtual_file_stats(F.database_id, F.file_id) AS U;
GO
-- How full each log is, and what keeps it from being used again. The first thing to know when it is full.
CREATE OR ALTER VIEW mon.DatabaseLog
AS
SELECT
    D.name AS DatabaseName, D.log_reuse_wait_desc COLLATE DATABASE_DEFAULT AS WaitsFor,
    CONVERT(bigint, S.total_log_size_mb * 1048576) AS SizeBytes, CONVERT(bigint, S.active_log_size_mb * 1048576) AS InUseBytes
FROM sys.databases AS D
CROSS APPLY sys.dm_db_log_stats(D.database_id) AS S
WHERE D.state = 0;
GO
-- By the folder of the files, because on Linux SQL Server does not say where a disk is mounted. One file in each folder
-- is enough, of the database with the lowest number: that one is not in the availability group. To ask about a database
-- takes a lock on it, and after a failover the old primary would keep the question waiting for as long as it reverts.
CREATE OR ALTER VIEW mon.Disk
AS
SELECT F.Folder, V.total_bytes AS SizeBytes, V.available_bytes AS FreeBytes
FROM
(
    SELECT P.Folder, F.database_id, F.file_id, ROW_NUMBER() OVER (PARTITION BY P.Folder ORDER BY F.database_id, F.file_id) AS Place
    FROM sys.master_files AS F
    INNER JOIN sys.databases AS D ON D.database_id = F.database_id AND D.state = 0
    CROSS APPLY (SELECT LEFT(F.physical_name, LEN(F.physical_name) - CHARINDEX(N'/', REVERSE(F.physical_name))) AS Folder) AS P
) AS F
CROSS APPLY sys.dm_os_volume_stats(F.database_id, F.file_id) AS V
WHERE F.Place = 1;
GO
CREATE OR ALTER VIEW mon.Blocking
AS
WITH Waiting AS
(
    SELECT R.wait_time
    FROM sys.dm_exec_requests AS R
    INNER JOIN sys.dm_exec_sessions AS S ON S.session_id = R.session_id
    INNER JOIN sys.dm_exec_sessions AS B ON B.session_id = R.blocking_session_id
    -- In every failover sessions of SQL Server itself wait for each other. There is nobody to call about that.
    WHERE S.is_user_process = 1 OR B.is_user_process = 1
)
SELECT
    (SELECT COUNT(*) FROM Waiting) AS Waiting,
    (SELECT COALESCE(MAX(wait_time), 0) / 1000.0 FROM Waiting) AS LongestS,
    (
        SELECT COALESCE(MAX(DATEDIFF(SECOND, T.transaction_begin_time, SYSDATETIME())), 0)
        FROM sys.dm_tran_active_transactions AS T
        INNER JOIN sys.dm_tran_session_transactions AS S ON S.transaction_id = T.transaction_id AND S.is_user_transaction = 1
    ) AS OldestTransactionS;
GO
CREATE OR ALTER VIEW mon.WaitTime
AS
SELECT C.WaitedFor, SUM(W.wait_time_ms) / 1000.0 AS WaitS, SUM(W.signal_wait_time_ms) / 1000.0 AS SignalS
FROM sys.dm_os_wait_stats AS W
CROSS APPLY perf.WaitCategory(W.wait_type) AS C
WHERE NOT EXISTS (SELECT 1 FROM perf.IdleWait AS I WHERE I.WaitType = W.wait_type COLLATE DATABASE_DEFAULT)
GROUP BY C.WaitedFor;
GO
-- The server's own counters in one row. The first five are called "per second" in there, but they only add up.
CREATE OR ALTER VIEW mon.Activity
AS
SELECT
    MAX(IIF(C.counter_name = N'Batch Requests/sec', C.cntr_value, 0)) AS Batches,
    MAX(IIF(C.counter_name = N'SQL Compilations/sec', C.cntr_value, 0)) AS Compilations,
    MAX(IIF(C.counter_name = N'Transactions/sec', C.cntr_value, 0)) AS Transactions,
    MAX(IIF(C.counter_name = N'Lock Waits/sec', C.cntr_value, 0)) AS LockWaits,
    MAX(IIF(C.counter_name = N'Number of Deadlocks/sec', C.cntr_value, 0)) AS Deadlocks,
    MAX(I.process_kernel_time_ms + I.process_user_time_ms) / 1000.0 AS ProcessorS,
    MAX(IIF(C.counter_name = N'User Connections', C.cntr_value, 0)) AS Connections,
    MAX(IIF(C.counter_name = N'Page life expectancy', C.cntr_value, 0)) AS PageLifeS,
    MAX(IIF(C.counter_name = N'Memory Grants Pending', C.cntr_value, 0)) AS WaitForMemory,
    MAX(IIF(C.counter_name = N'Total Server Memory (KB)', C.cntr_value, 0)) * 1024 AS UsedBytes,
    MAX(IIF(C.counter_name = N'Target Server Memory (KB)', C.cntr_value, 0)) * 1024 AS WantedBytes
FROM sys.dm_os_performance_counters AS C
CROSS JOIN sys.dm_os_sys_info AS I
-- The sums. The same counters also exist for each database, each kind of lock and each memory node.
WHERE C.instance_name IN (N'', N'_Total');
GO
-- The certificates between the replicas and for the backups. Without the second one no backup can be read.
CREATE OR ALTER VIEW mon.Certificate
AS
SELECT C.name AS CertificateName, DATEDIFF(DAY, SYSUTCDATETIME(), C.expiry_date) AS DaysLeft
FROM master.sys.certificates AS C
WHERE C.name NOT LIKE N'##%';
GO
-- Pages that a query, a backup or a check found damaged. 4, 5 and 7: restored, repaired and deallocated since then.
--
-- In the group a damaged page comes back from another replica within seconds, and nobody would hear of it. But a disk
-- that has returned something else than what was written to it once will do so again.
CREATE OR ALTER VIEW mon.DamagedPage
AS
SELECT
    COUNT(IIF(event_type NOT IN (4, 5, 7), 1, NULL)) AS Pages,
    COUNT(IIF(event_type IN (4, 5, 7) AND last_update_date > DATEADD(DAY, -7, SYSDATETIME()), 1, NULL)) AS RepairedThisWeek
FROM msdb.dbo.suspect_pages;
