-- Who changed what. SQL Server Audit writes it into files next to the error log, and nobody can undo that with the
-- transaction it belonged to, which is the trouble with a trigger that writes into a table.
--
-- It does not write down that somebody has read the state of the server (VIEW SERVER STATE, or 'VSST' as a number: the
-- filter takes no names here). The monitoring reads it all day. With that in it, the 200 MB were full in less than two
-- days, and every real change was gone.
--
-- If the disk is full the server goes on without the audit (ON_FAILURE = CONTINUE). For this company a shop that cannot
-- sell is worse than an hour that nobody wrote down. A bank would decide the other way round.
CREATE OR ALTER PROCEDURE sec.EnsureAudit
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Folder nvarchar(260), @Audit nvarchar(max), @What nvarchar(max), @Definition binary(32);

    SET @Folder = CONVERT(nvarchar(260), SERVERPROPERTY('ErrorLogFileName'));
    SET @Folder = LEFT(@Folder, LEN(@Folder) - CHARINDEX(N'/', REVERSE(@Folder)) + 1);
    SET @Audit = N'
        CREATE SERVER AUDIT dba_changes
        TO FILE (FILEPATH = N''' + @Folder + N''', MAXSIZE = 20 MB, MAX_ROLLOVER_FILES = 10)
        WITH (QUEUE_DELAY = 1000, ON_FAILURE = CONTINUE)
        WHERE database_name <> N''tempdb'' AND action_id <> ' + CONVERT(nvarchar(10), CONVERT(int, 0x54535356)) + N';';
    SET @What = N'
        CREATE SERVER AUDIT SPECIFICATION dba_changes FOR SERVER AUDIT dba_changes
            ADD (FAILED_LOGIN_GROUP),
            ADD (SERVER_PRINCIPAL_CHANGE_GROUP), ADD (LOGIN_CHANGE_PASSWORD_GROUP), ADD (SERVER_ROLE_MEMBER_CHANGE_GROUP),
            ADD (SERVER_PERMISSION_CHANGE_GROUP), ADD (SERVER_OBJECT_CHANGE_GROUP), ADD (SERVER_OPERATION_GROUP),
            ADD (DATABASE_CHANGE_GROUP), ADD (DATABASE_PRINCIPAL_CHANGE_GROUP), ADD (DATABASE_ROLE_MEMBER_CHANGE_GROUP),
            ADD (DATABASE_PERMISSION_CHANGE_GROUP), ADD (SCHEMA_OBJECT_CHANGE_GROUP), ADD (SCHEMA_OBJECT_PERMISSION_CHANGE_GROUP),
            ADD (AUDIT_CHANGE_GROUP)
        WITH (STATE = ON);';
    SET @Definition = HASHBYTES('SHA2_256', CONCAT(@Audit, @What));

    IF NOT EXISTS (SELECT 1 FROM cfg.Installed WHERE Name = N'dba_changes' AND Definition = @Definition)
    BEGIN
        IF EXISTS (SELECT 1 FROM sys.server_audit_specifications WHERE name = N'dba_changes')
            EXEC master.sys.sp_executesql N'
                ALTER SERVER AUDIT SPECIFICATION dba_changes WITH (STATE = OFF);
                DROP SERVER AUDIT SPECIFICATION dba_changes;';
        IF EXISTS (SELECT 1 FROM sys.server_audits WHERE name = N'dba_changes')
            EXEC master.sys.sp_executesql N'
                ALTER SERVER AUDIT dba_changes WITH (STATE = OFF);
                DROP SERVER AUDIT dba_changes;';
    END;
    IF NOT EXISTS (SELECT 1 FROM sys.server_audits WHERE name = N'dba_changes')
    BEGIN
        EXEC master.sys.sp_executesql @Audit;
        EXEC master.sys.sp_executesql @What;
        DELETE FROM cfg.Installed WHERE Name = N'dba_changes';
        INSERT INTO cfg.Installed (Name, Definition) VALUES (N'dba_changes', @Definition);
        PRINT N'changed: made the audit dba_changes';
    END;
    IF EXISTS (SELECT 1 FROM sys.server_audits WHERE name = N'dba_changes' AND is_state_enabled = 0)
        EXEC master.sys.sp_executesql N'ALTER SERVER AUDIT dba_changes WITH (STATE = ON);';
END;
GO
-- What the audit has written down since a moment (UTC), the latest first. The same thing done many times is one row with
-- its number of times. Otherwise nobody would find anything: the cluster renews its lease every ten seconds, and during
-- a failover every till knocks several times a second. SQL Server keeps passwords out of the audit by itself.
CREATE OR ALTER PROCEDURE sec.ShowChanges
    @Since        datetime2(0) = NULL,      -- NULL: the last day
    @DatabaseName sysname = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @From datetime2(0) = COALESCE(@Since, DATEADD(DAY, -1, SYSUTCDATETIME())), @Path nvarchar(260);

    SET @Path = CONVERT(nvarchar(260), SERVERPROPERTY('ErrorLogFileName'));
    SET @Path = LEFT(@Path, LEN(@Path) - CHARINDEX(N'/', REVERSE(@Path)) + 1) + N'dba_changes_*.sqlaudit';

    WITH Entry AS
    (
        SELECT
            A.event_time AS HappenedAt, TRIM(N.name) AS Action, IIF(A.succeeded = 1, 'yes', 'no') AS Succeeded,
            A.server_principal_name AS LoginName, NULLIF(A.client_ip, N'') AS FromAddress, NULLIF(A.application_name, N'') AS Program,
            NULLIF(A.database_name, N'') AS DatabaseName,
            CONCAT_WS(N'.', NULLIF(A.schema_name, N''), NULLIF(A.object_name, N'')) AS ObjectName,
            LEFT(COALESCE(NULLIF(A.statement, N''), A.additional_information), 2000) AS Statement
        FROM sys.fn_get_audit_file(@Path, DEFAULT, DEFAULT) AS A
        LEFT JOIN (SELECT action_id, MIN(name) AS name FROM sys.dm_audit_actions GROUP BY action_id) AS N ON N.action_id = A.action_id
        WHERE A.event_time >= @From AND (@DatabaseName IS NULL OR A.database_name = @DatabaseName)
    )
    SELECT
        CONVERT(datetime2(0), MIN(HappenedAt)) AS FirstAt, CONVERT(datetime2(0), MAX(HappenedAt)) AS LastAt, COUNT(*) AS Times,
        Action, Succeeded, LoginName, FromAddress, Program, DatabaseName, ObjectName, Statement
    FROM Entry
    GROUP BY Action, Succeeded, LoginName, FromAddress, Program, DatabaseName, ObjectName, Statement
    ORDER BY MAX(HappenedAt) DESC;
END;
GO
-- Logins live in master, and master is not in the availability group. If one is missing on a replica nobody notices
-- until that replica is the primary, and then nobody gets in. So every server is asked: are there users in the
-- databases here whose login does not exist here? The fix is `make servers`, which gives all of them the same logins
-- with the same SIDs.
CREATE OR ALTER PROCEDURE sec.CheckUsers
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Name sysname, @Execute nvarchar(300), @RunId bigint, @Detail nvarchar(2048), @Asked int = 0, @Gone nvarchar(1000);

    CREATE TABLE #Orphan (DatabaseName sysname NOT NULL, UserName sysname NOT NULL);

    EXEC ops.StartRun @Task = N'users without a login', @RunId = @RunId OUTPUT;
    DECLARE Readable CURSOR LOCAL STATIC FOR
        SELECT name FROM sys.databases WHERE state = 0 AND HAS_DBACCESS(name) = 1 AND database_id <> 2 ORDER BY database_id;
    OPEN Readable;
    FETCH NEXT FROM Readable INTO @Name;
    WHILE @@FETCH_STATUS = 0
    BEGIN
        SET @Execute = QUOTENAME(@Name) + N'.sys.sp_executesql';
        BEGIN TRY
            INSERT INTO #Orphan (DatabaseName, UserName)
            EXEC @Execute N'
                SELECT DB_NAME(), U.name
                FROM sys.database_principals AS U
                LEFT JOIN sys.server_principals AS L ON L.sid = U.sid
                WHERE U.type = ''S'' AND U.authentication_type = 1 AND U.principal_id > 4 AND L.sid IS NULL;';
            SET @Asked += 1;
        END TRY
        BEGIN CATCH
            -- A restored copy can be dropped at any moment, or a restore has it for itself. Everything else is an error.
            IF EXISTS (SELECT 1 FROM sys.databases WHERE name = @Name AND state = 0 AND HAS_DBACCESS(name) = 1)
            BEGIN;
                SET @Detail = ops.CaughtError();
                EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
                THROW;
            END;
            SET @Gone = CONCAT(@Gone + N', ', @Name);
        END CATCH;
        FETCH NEXT FROM Readable INTO @Name;
    END;

    SELECT @Detail = STRING_AGG(CONVERT(nvarchar(max), CONCAT(DatabaseName, N'.', UserName)), N', ') FROM #Orphan;
    IF @Detail IS NOT NULL
    BEGIN
        EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        SET @Detail = CONCAT(N'Users without a login on this server: ', @Detail);
        THROW 55081, @Detail, 1;
    END;
    SET @Detail = CONCAT(@Asked, N' databases', N'. Gone or closed before they were asked: ' + @Gone);
    EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
END;
GO
-- One number for all logins of this server: names, SIDs, whether they may come in, roles and permissions. It has to be
-- the same on all replicas. Passwords are not in it, because each server salts its hashes in its own way. What somebody
-- may use is in it by name: the same group can have another number on every server. A permission on something that is
-- gone does not count. SQL Server keeps it after DROP AVAILABILITY GROUP.
CREATE OR ALTER VIEW sec.LoginChecksum
AS
SELECT
    CHECKSUM_AGG(CHECKSUM(P.name, P.sid, P.type, P.is_disabled, P.default_database_name, R.Roles, G.Granted)) AS Value,
    COUNT(*) AS Logins
FROM sys.server_principals AS P
OUTER APPLY
(
    SELECT STRING_AGG(R.name, N',') WITHIN GROUP (ORDER BY R.name) AS Roles
    FROM sys.server_role_members AS M
    INNER JOIN sys.server_principals AS R ON R.principal_id = M.role_principal_id
    WHERE M.member_principal_id = P.principal_id
) AS R
OUTER APPLY
(
    SELECT STRING_AGG(CONCAT(G.state, G.type, G.class, O.Name), N',') WITHIN GROUP (ORDER BY G.class, G.type, O.Name) AS Granted
    FROM sys.server_permissions AS G
    CROSS APPLY
    (
        SELECT N'' COLLATE DATABASE_DEFAULT AS Name WHERE G.class = 100
        UNION ALL
        SELECT L.name COLLATE DATABASE_DEFAULT FROM sys.server_principals AS L WHERE G.class = 101 AND L.principal_id = G.major_id
        UNION ALL
        SELECT E.name COLLATE DATABASE_DEFAULT FROM sys.endpoints AS E WHERE G.class = 105 AND E.endpoint_id = G.major_id
        UNION ALL
        SELECT A.name COLLATE DATABASE_DEFAULT
        FROM sys.availability_groups AS A
        INNER JOIN sys.availability_replicas AS R ON R.group_id = A.group_id
        WHERE G.class = 108 AND R.replica_metadata_id = G.major_id
    ) AS O
    WHERE G.grantee_principal_id = P.principal_id
) AS G
WHERE P.type IN ('S', 'U', 'G') AND P.name NOT LIKE N'##%' AND P.name NOT LIKE N'NT %' AND P.name NOT LIKE N'BUILTIN%';
