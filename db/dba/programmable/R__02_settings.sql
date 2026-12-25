-- Where a server differs from what cfg.InstanceSetting, cfg.DatabaseSetting and bak.Policy say.
CREATE OR ALTER VIEW cfg.Drift
AS
WITH Instance AS
(
    SELECT S.Name, S.Value, S.Reason, ROW_NUMBER() OVER (PARTITION BY S.Name ORDER BY S.ServerName DESC) AS Choice
    FROM cfg.InstanceSetting AS S
    WHERE S.ServerName IS NULL OR S.ServerName = @@SERVERNAME   -- a value for this server goes before the general one
),
UserDatabase AS
(
    SELECT D.*, P.LogEveryMin
    FROM sys.databases AS D
    INNER JOIN bak.Policy AS P ON P.DatabaseName = D.name
    WHERE D.database_id > 4 AND D.state = 0
),
Found AS
(
    -- The system's own texts have a collation of their own.
    SELECT D.name AS DatabaseName, V.Name, V.Value COLLATE DATABASE_DEFAULT AS Value
    FROM UserDatabase AS D
    CROSS APPLY
    (
        VALUES
            (N'page_verify_option_desc', CONVERT(nvarchar(60), D.page_verify_option_desc)),
            (N'is_auto_shrink_on', CONVERT(nvarchar(60), D.is_auto_shrink_on)),
            (N'is_auto_close_on', CONVERT(nvarchar(60), D.is_auto_close_on)),
            (N'is_auto_create_stats_on', CONVERT(nvarchar(60), D.is_auto_create_stats_on)),
            (N'is_auto_update_stats_on', CONVERT(nvarchar(60), D.is_auto_update_stats_on)),
            (N'is_trustworthy_on', CONVERT(nvarchar(60), D.is_trustworthy_on)),
            (N'is_query_store_on', CONVERT(nvarchar(60), D.is_query_store_on)),
            (N'compatibility_level', CONVERT(nvarchar(60), D.compatibility_level)),
            (N'owner', IIF(D.owner_sid = 0x01, N'sa', CONVERT(nvarchar(60), SUSER_SNAME(D.owner_sid))))
    ) AS V (Name, Value)
)
SELECT
    'instance' AS Area, CONVERT(sysname, @@SERVERNAME) AS ObjectName, I.Name AS Setting,
    CONVERT(nvarchar(60), I.Value) AS Expected, CONVERT(nvarchar(60), C.value_in_use) AS Found, I.Reason
FROM Instance AS I
INNER JOIN sys.configurations AS C ON C.name = I.Name
WHERE I.Choice = 1 AND CONVERT(int, C.value_in_use) <> I.Value
UNION ALL
SELECT 'database', F.DatabaseName, S.Name, S.Expected, F.Value, S.Reason
FROM cfg.DatabaseSetting AS S
INNER JOIN Found AS F ON F.Name = S.Name
WHERE F.Value IS NULL OR F.Value <> S.Expected
UNION ALL
SELECT
    'database', D.name, N'recovery_model_desc', N'FULL', D.recovery_model_desc COLLATE DATABASE_DEFAULT,
    N'Without it there are no log backups, and a restore can only go back to the last full one.'
FROM UserDatabase AS D
WHERE D.LogEveryMin IS NOT NULL AND D.recovery_model <> 1
UNION ALL
-- Work goes round the files in proportion to their free space, so they have to be of one size.
SELECT
    'tempdb', N'tempdb', N'files', CONCAT(MIN(I.cpu_count), N' of one size'),
    CONCAT(COUNT(*), N' in ', COUNT(DISTINCT F.size), IIF(COUNT(DISTINCT F.size) = 1, N' size', N' sizes')),
    N'One file for each core, up to eight, or everybody waits for the same allocation page.'
FROM tempdb.sys.database_files AS F
CROSS JOIN (SELECT IIF(cpu_count > 8, 8, cpu_count) AS cpu_count FROM sys.dm_os_sys_info) AS I
WHERE F.type = 0
HAVING COUNT(*) <> MIN(I.cpu_count) OR COUNT(DISTINCT F.size) > 1
UNION ALL
SELECT
    'tempdb', N'tempdb', F.name, N'/sql/tempdb', F.physical_name,
    N'On a disk of its own, so that a query that sorts too much fills that one and not the disk with the data.'
FROM sys.master_files AS F
WHERE F.database_id = 2 AND F.physical_name NOT LIKE N'/sql/tempdb/%';
GO
-- Puts right what can be put right while everybody works. What is left shows in cfg.Drift afterwards. tempdb is one of
-- those: its files only move when SQL Server starts, so db/instance/tempdb.sql does it during the installation.
CREATE OR ALTER PROCEDURE cfg.Apply
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Area varchar(8), @Object sysname, @Setting nvarchar(70), @Expected nvarchar(60), @Found nvarchar(60);
    DECLARE @Value int, @Sql nvarchar(max);

    -- In this order, because the others are hidden while it is off.
    IF EXISTS (SELECT 1 FROM cfg.Drift WHERE Setting = N'show advanced options')
    BEGIN
        EXEC sys.sp_configure 'show advanced options', 1;
        EXEC sys.sp_executesql N'RECONFIGURE;';
    END;

    DECLARE Difference CURSOR LOCAL STATIC FOR
        SELECT Area, ObjectName, Setting, Expected, Found FROM cfg.Drift WHERE Area IN ('instance', 'database');
    OPEN Difference;
    FETCH NEXT FROM Difference INTO @Area, @Object, @Setting, @Expected, @Found;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @Sql = NULL;
        IF @Area = 'instance'
        BEGIN
            SET @Value = CONVERT(int, @Expected);
            EXEC sys.sp_configure @Setting, @Value;
            SET @Sql = N'RECONFIGURE;';
        END;
        ELSE IF ops.DatabaseRole(@Object) IN ('PRIMARY', 'ALONE')    -- a secondary gets it from the primary
            SELECT @Sql = CASE
                WHEN Name = N'owner' THEN N'ALTER AUTHORIZATION ON DATABASE::' + QUOTENAME(@Object) + N' TO sa;'
                ELSE N'ALTER DATABASE ' + QUOTENAME(@Object) + N' ' + Correction + N';'
            END
            FROM cfg.DatabaseSetting
            WHERE Name = @Setting;
        IF @Sql IS NOT NULL
        BEGIN
            EXEC sys.sp_executesql @Sql;
            PRINT CONCAT(N'changed: ', @Object, N', ', @Setting, N': ', @Found, N' -> ', @Expected);
        END;
        FETCH NEXT FROM Difference INTO @Area, @Object, @Setting, @Expected, @Found;
    END;

    EXEC perf.EnsureEventSession;
    EXEC sec.EnsureAudit;

    MERGE INTO bak.Store WITH (HOLDLOCK) AS S
    USING (SELECT 1 AS OnlyRow, MIN(name) AS Url FROM sys.credentials WHERE name LIKE N's3://%' HAVING COUNT(*) = 1) AS C
        ON C.OnlyRow = S.OnlyRow
    WHEN MATCHED AND S.Url <> C.Url COLLATE DATABASE_DEFAULT THEN UPDATE SET Url = C.Url
    WHEN NOT MATCHED THEN INSERT (OnlyRow, Url) VALUES (C.OnlyRow, C.Url);
END;
