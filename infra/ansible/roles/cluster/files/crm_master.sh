#!/bin/bash
# Stands in front of the cluster's own command of this name, because /usr/local/sbin comes first in the PATH.
#
# Microsoft's agent gives ten points to every secondary, also to one that is behind. When the primary is gone the cluster
# may choose that one. SQL Server refuses, the server is barred for a minute, and if only one other is left, that one fails
# as well, for lack of a second voice. So they take turns, forever: docs/postmortems/27-the-wrong-one-first.md
#
# Here one that is behind gets five points. If SQL Server does not say how it is, the agent's word counts.
set -euo pipefail

real=/usr/sbin/crm_master

databases_behind() {
    local login password
    { read -r login; read -r password; } </var/opt/mssql/secrets/passwd
    SQLCMDPASSWORD=$password /opt/mssql-tools18/bin/sqlcmd -b -h -1 -S localhost -U "$login" -l 5 -t 5 -Q "
SET NOCOUNT ON;
SELECT COUNT(*)
FROM sys.dm_hadr_database_replica_cluster_states AS D
INNER JOIN sys.dm_hadr_availability_replica_states AS R ON R.replica_id = D.replica_id AND R.is_local = 1
WHERE D.is_failover_ready = 0"
}

if [ "$*" = "-v 10 -l reboot" ] && behind=$(databases_behind) && ((behind > 0)); then
    exec "$real" -v 5 -l reboot
fi
exec "$real" "$@"
