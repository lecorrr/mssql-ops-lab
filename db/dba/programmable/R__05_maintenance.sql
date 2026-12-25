-- Checks every page of the databases that this server looks after. Damage is not replicated, so each server has to
-- look at its own disks. On a secondary the check works on a snapshot that SQL Server makes for itself.
CREATE OR ALTER PROCEDURE maint.CheckDatabases
    @DatabaseName sysname = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @Sql nvarchar(max), @Damage int, @RunId bigint, @Detail nvarchar(2048), @Failed int = 0;

    DECLARE Checked CURSOR LOCAL STATIC FOR
        SELECT D.name
        FROM sys.databases AS D
        INNER JOIN bak.Policy AS P ON P.DatabaseName = D.name
        WHERE D.state = 0 AND (@DatabaseName IS NULL OR D.name = @DatabaseName);
    OPEN Checked;
    FETCH NEXT FROM Checked INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC ops.StartRun @Task = N'integrity', @DatabaseName = @Name, @RunId = @RunId OUTPUT;
        SET @Damage = 0;
        SET @Detail = NULL;
        BEGIN TRY
            SET @Sql = N'DBCC CHECKDB (' + QUOTENAME(@Name, '''') + N') WITH NO_INFOMSGS;';
            EXEC @Damage = sys.sp_executesql @Sql;
        END TRY
        BEGIN CATCH
            SET @Damage = ERROR_NUMBER();
            SET @Detail = ERROR_MESSAGE();
        END CATCH;
        IF @Damage <> 0
        BEGIN
            SET @Failed += 1;
            SET @Detail = CONCAT(N'DBCC CHECKDB: error ', @Damage, N'. ', @Detail);
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        END;
        ELSE
            EXEC ops.FinishRun @RunId = @RunId;
        FETCH NEXT FROM Checked INTO @Name;
    END;
    IF @Failed > 0
        THROW 55061, 'DBCC CHECKDB found damage. docs/runbooks/damaged-page.md says what to do first.', 1;
END;
GO
-- Updates the statistics that have fallen behind: those whose table has had more changes than the square root of a
-- thousand times its rows, which is the limit at which SQL Server would do it too, in the middle of somebody's query
-- and from a small sample.
CREATE OR ALTER PROCEDURE maint.UpdateStatistics
    @DatabaseName sysname = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @Sql nvarchar(max), @RunId bigint, @Detail nvarchar(2048), @Failed int = 0, @Count int;

    DECLARE Mine CURSOR LOCAL STATIC FOR
        SELECT D.name
        FROM sys.databases AS D
        INNER JOIN bak.Policy AS P ON P.DatabaseName = D.name
        WHERE D.database_id > 4 AND D.state = 0 AND ops.DatabaseRole(D.name) IN ('PRIMARY', 'ALONE')
            AND (@DatabaseName IS NULL OR D.name = @DatabaseName);
    OPEN Mine;
    FETCH NEXT FROM Mine INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC ops.StartRun @Task = N'statistics', @DatabaseName = @Name, @RunId = @RunId OUTPUT;
        BEGIN TRY
            SET @Sql = N'
SET @Work = NULL;
SELECT
    @Count = COUNT(*),
    @Work = STRING_AGG(CONVERT(nvarchar(max), CONCAT(N''UPDATE STATISTICS '', QUOTENAME(OBJECT_SCHEMA_NAME(S.object_id)), N''.'',
        QUOTENAME(O.name), N'' '', QUOTENAME(S.name), IIF(P.rows > 20000000, N'' WITH SAMPLE 10 PERCENT;'', N'' WITH FULLSCAN;''))), N'' '')
FROM ' + QUOTENAME(@Name) + N'.sys.stats AS S
INNER JOIN ' + QUOTENAME(@Name) + N'.sys.objects AS O ON O.object_id = S.object_id AND O.is_ms_shipped = 0 AND O.type IN (''U'', ''V'')
CROSS APPLY ' + QUOTENAME(@Name) + N'.sys.dm_db_stats_properties(S.object_id, S.stats_id) AS P
WHERE P.modification_counter >= SQRT(1000.0 * P.rows);';
            SET @Sql = REPLACE(@Sql, N'OBJECT_SCHEMA_NAME(S.object_id)',
                N'OBJECT_SCHEMA_NAME(S.object_id, DB_ID(' + QUOTENAME(@Name, '''') + N'))');
            DECLARE @Work nvarchar(max);
            EXEC sys.sp_executesql @Sql, N'@Work nvarchar(max) OUTPUT, @Count int OUTPUT', @Work = @Work OUTPUT, @Count = @Count OUTPUT;
            IF @Work IS NOT NULL
            BEGIN
                SET @Sql = QUOTENAME(@Name) + N'.sys.sp_executesql';
                EXEC @Sql @Work;
            END;
            SET @Detail = CONCAT(@Count, N' statistics');
            EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
        END TRY
        BEGIN CATCH
            SET @Detail = ops.CaughtError();
            SET @Failed += 1;
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        END CATCH;
        FETCH NEXT FROM Mine INTO @Name;
    END;
    IF @Failed > 0
        THROW 55062, @Detail, 1;
END;
GO
-- Rebuilds the indexes that waste memory with half-empty pages. Order on the disk matters little any more, so a full
-- but untidy index is left alone.
--
-- Everybody can go on working meanwhile (ONLINE), a rebuild that is stopped goes on where it was (RESUMABLE), and one
-- that would have to wait for a lock gives up itself instead of making everybody queue behind it.
CREATE OR ALTER PROCEDURE maint.RebuildIndexes
    @DatabaseName sysname = NULL,
    @MaxMinutes   int = 60,         -- no new index is started after this
    @MinPages     int = 1000,
    @MinFullPct   int = 70          -- a page that is fuller than this is full enough
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @Sql nvarchar(max), @RunId bigint, @Detail nvarchar(2048), @Failed int = 0, @Done int, @Mb bigint;
    DECLARE @Statement nvarchar(max), @IndexMb bigint, @Until datetime2(0) = DATEADD(MINUTE, @MaxMinutes, SYSDATETIME());

    CREATE TABLE #Index (Statement nvarchar(max) NOT NULL, Mb bigint NOT NULL);

    DECLARE Mine CURSOR LOCAL STATIC FOR
        SELECT D.name
        FROM sys.databases AS D
        INNER JOIN bak.Policy AS P ON P.DatabaseName = D.name
        WHERE D.database_id > 4 AND D.state = 0 AND ops.DatabaseRole(D.name) IN ('PRIMARY', 'ALONE')
            AND (@DatabaseName IS NULL OR D.name = @DatabaseName);
    OPEN Mine;
    FETCH NEXT FROM Mine INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SELECT @Done = 0, @Mb = 0;
        EXEC ops.StartRun @Task = N'indexes', @DatabaseName = @Name, @RunId = @RunId OUTPUT;
        BEGIN TRY
            TRUNCATE TABLE #Index;
            -- First what an earlier run did not finish. Then the rest, the most wasteful first.
            SET @Sql = N'USE ' + QUOTENAME(@Name) + N';
INSERT INTO #Index (Statement, Mb)
SELECT CONCAT(N''ALTER INDEX '', QUOTENAME(name), N'' ON '', QUOTENAME(OBJECT_SCHEMA_NAME(object_id)), N''.'',
    QUOTENAME(OBJECT_NAME(object_id)), N'' RESUME WITH (MAX_DURATION = @Left MINUTES);''), page_count / 128 + 1000000
FROM sys.index_resumable_operations
WHERE state_desc = N''PAUSED'';

INSERT INTO #Index (Statement, Mb)
SELECT CONCAT(N''ALTER INDEX '', QUOTENAME(I.name), N'' ON '', QUOTENAME(OBJECT_SCHEMA_NAME(I.object_id)), N''.'',
    QUOTENAME(O.name), N'' REBUILD WITH (ONLINE = ON (WAIT_AT_LOW_PRIORITY (MAX_DURATION = 1 MINUTES, ABORT_AFTER_WAIT = SELF)),'',
    N'' RESUMABLE = ON, MAX_DURATION = @Left MINUTES);''), S.page_count / 128
FROM sys.indexes AS I
INNER JOIN sys.objects AS O ON O.object_id = I.object_id AND O.is_ms_shipped = 0 AND O.type = ''U''
INNER JOIN sys.dm_db_partition_stats AS U ON U.object_id = I.object_id AND U.index_id = I.index_id AND U.used_page_count >= @MinPages
CROSS APPLY sys.dm_db_index_physical_stats(DB_ID(), I.object_id, I.index_id, NULL, ''SAMPLED'') AS S
WHERE I.type IN (1, 2) AND I.is_disabled = 0 AND I.data_space_id < 65601 AND S.index_level = 0
    AND S.alloc_unit_type_desc = N''IN_ROW_DATA'' AND S.page_count >= @MinPages AND S.avg_page_space_used_in_percent < @MinFullPct
    AND NOT EXISTS (SELECT 1 FROM sys.index_resumable_operations AS R WHERE R.object_id = I.object_id AND R.index_id = I.index_id);';
            EXEC sys.sp_executesql @Sql, N'@MinPages int, @MinFullPct int', @MinPages = @MinPages, @MinFullPct = @MinFullPct;

            DECLARE Work CURSOR LOCAL STATIC FOR SELECT Statement, Mb % 1000000 FROM #Index ORDER BY Mb DESC;
            OPEN Work;
            FETCH NEXT FROM Work INTO @Statement, @IndexMb;
            WHILE @@FETCH_STATUS = 0 AND SYSDATETIME() < @Until
            BEGIN
                -- It pauses by itself when the time is up.
                SET @Statement = REPLACE(@Statement, N'@Left', DATEDIFF(MINUTE, SYSDATETIME(), @Until) + 1);
                SET @Sql = QUOTENAME(@Name) + N'.sys.sp_executesql';
                EXEC @Sql @Statement;
                SET @Done += 1;
                SET @Mb += @IndexMb;
                FETCH NEXT FROM Work INTO @Statement, @IndexMb;
            END;
            CLOSE Work;
            DEALLOCATE Work;
            SELECT @Detail = CONCAT(@Done, N' of ', COUNT(*), N' indexes, ', @Mb, N' MB') FROM #Index;
            EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
        END TRY
        BEGIN CATCH
            SET @Detail = ops.CaughtError();
            SET @Failed += 1;
            IF CURSOR_STATUS('local', 'Work') >= -1
            BEGIN
                IF CURSOR_STATUS('local', 'Work') >= 0
                    CLOSE Work;
                DEALLOCATE Work;
            END;
            EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        END CATCH;
        FETCH NEXT FROM Mine INTO @Name;
    END;
    IF @Failed > 0
        THROW 55063, @Detail, 1;
END;
