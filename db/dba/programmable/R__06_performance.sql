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
