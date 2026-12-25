-- On the recovery server: forgets the publication, its publishers and everything that was on its way. For a group that
-- was built anew. The website's tables stay as they are until the next snapshot replaces them.
--
-- sp_dropdistributor would do all this in one step, but it also wants to switch off publishing in every database here
-- that is marked for it. The delayed copy has that mark from its source, and nobody can write to it (error 3906).
SET NOCOUNT ON;

DECLARE @Name sysname, @Running bit, @Tries int = 0;

DECLARE Agent CURSOR LOCAL STATIC FOR
    SELECT J.name, IIF(A.start_execution_date IS NOT NULL AND A.stop_execution_date IS NULL, 1, 0)
    FROM msdb.dbo.sysjobs AS J
    INNER JOIN msdb.dbo.syscategories AS C ON C.category_id = J.category_id
    LEFT JOIN msdb.dbo.sysjobactivity AS A ON A.job_id = J.job_id AND A.session_id = (SELECT MAX(session_id) FROM msdb.dbo.syssessions)
    WHERE C.name IN (N'REPL-LogReader', N'REPL-Distribution', N'REPL-Snapshot');
OPEN Agent;
FETCH NEXT FROM Agent INTO @Name, @Running;
WHILE @@FETCH_STATUS = 0
BEGIN
    IF @Running = 1
        EXEC msdb.dbo.sp_stop_job @job_name = @Name;
    EXEC msdb.dbo.sp_delete_job @job_name = @Name;
    FETCH NEXT FROM Agent INTO @Name, @Running;
END;

-- A new server has never been a distributor, and does not even have the table.
IF OBJECT_ID(N'msdb.dbo.MSdistpublishers') IS NOT NULL
BEGIN
    DECLARE Publisher CURSOR LOCAL STATIC FOR SELECT name FROM msdb.dbo.MSdistpublishers;
    OPEN Publisher;
    FETCH NEXT FROM Publisher INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        EXEC sys.sp_dropdistpublisher @publisher = @Name, @no_checks = 1, @ignore_distributor = 1;
        FETCH NEXT FROM Publisher INTO @Name;
    END;
END;

-- An agent that was told to stop takes a moment to leave.
WHILE @Tries < 60 AND EXISTS (SELECT 1 FROM sys.dm_exec_sessions WHERE database_id = DB_ID(N'distribution') AND is_user_process = 1)
BEGIN
    WAITFOR DELAY '00:00:00.5';
    SET @Tries += 1;
END;
IF DB_ID(N'distribution') IS NOT NULL
    IF EXISTS (SELECT 1 FROM msdb.dbo.MSdistributiondbs WHERE name = N'distribution')
        EXEC sys.sp_dropdistributiondb @database = N'distribution';
    ELSE
    BEGIN
        -- It was cut off while it was being made. SQL Server has marked it already, but does not know it yet. A database
        -- with that mark can only be dropped when it is offline, and then its files stay.
        ALTER DATABASE distribution SET OFFLINE WITH ROLLBACK IMMEDIATE;
        DROP DATABASE distribution;
        EXEC sys.xp_delete_files N'/sql/data/distribution.MDF', N'/sql/log/distribution.LDF';
    END;
