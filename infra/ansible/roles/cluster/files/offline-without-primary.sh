#!/bin/bash
# Runs before the cluster starts. If a secondary finds no primary, it closes the group's databases until the cluster has
# chosen one.
#
# After a power cut of all servers there is no primary, and each secondary asks the old one. That one is there but has no
# role, so it does not answer, and every question takes ten seconds. Until then the new primary has nobody who confirms
# anything, and a database can miss that there is a new one. That copy stays behind for good:
# docs/postmortems/22-the-copy-that-was-left-behind.md
#
# Microsoft's agent does the same with the secondaries after every promotion. The cluster's next check opens them again.
set -euo pipefail

{ read -r login; read -r password; } </var/opt/mssql/secrets/passwd
SQLCMDPASSWORD=$password /opt/mssql-tools18/bin/sqlcmd -b -I -S localhost -U "$login" -l 10 -t 30 -Q "
SET NOCOUNT ON;
DECLARE @Order nvarchar(300) =
(
    SELECT N'ALTER AVAILABILITY GROUP ' + QUOTENAME(G.name) + N' OFFLINE'
    FROM sys.availability_groups AS G
    INNER JOIN sys.dm_hadr_availability_replica_states AS S ON S.group_id = G.group_id AND S.is_local = 1
    WHERE S.role_desc = N'SECONDARY' AND S.connected_state_desc = N'DISCONNECTED'
);
IF @Order IS NULL
    PRINT 'Nothing to do';
ELSE
BEGIN
    EXEC sys.sp_set_session_context @key = N'external_cluster', @value = N'yes';
    EXEC (@Order);
    PRINT 'Connected to no primary. The databases wait until the cluster has one';
END"
