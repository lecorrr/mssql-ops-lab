# A replica does not have everything

Alerts: `ReplicaNotSynchronized`, `ClusterActionFailed`

The replica could not take over without losing work, so the cluster chooses it only if there is no other. With one like
this, one more problem stops everybody.

## First

```bash
uv run opslab status
```

| The table says | It means |
|---|---|
| not connected | [server-down](server-down.md) |
| synchronizing | It is catching up. "not sent" and "not applied" have to become smaller. If "not sent" grows, look at the network; if "not applied" grows, look at its disk: [slow](slow.md) |
| reverting | It was the primary and takes back what nobody else had received. Some minutes. Let it |
| initializing | It gets a whole copy over the network. Let it |
| suspended | It was stopped by an error or by a person, and will not go on by itself. See below |
| not synchronizing | It is connected, but it does not take part, or it has no copy of this database. See below |

## Suspended

Find the reason first. Without that it is suspended again a moment later.

```bash
uv run opslab sql sql2 "SELECT DB_NAME(database_id) AS name, suspend_reason_desc AS reason FROM sys.dm_hadr_database_replica_states WHERE is_local = 1"
```

```bash
uv run opslab shell sql2 "grep -aE 'Error:|trade' /var/opt/mssql/log/errorlog | tail -40"
```

Usually it is a full disk: [disk-full](disk-full.md). Then:

```bash
uv run opslab sql sql2 --database master "ALTER DATABASE [trade] SET HADR RESUME"
```

## Not synchronizing

Does the server still know the group?

```bash
uv run opslab sql sql2 "SELECT name FROM sys.availability_groups"
```

**No row:** somebody has dropped the group there. The databases are still on its disk, so it can join again and gets
only what it has missed, instead of a whole copy. This does it. It also gives the cluster its rights on the group back,
which were dropped together with it:

```bash
uv run opslab servers
```

**One row:** then its copy may have failed. The primary knows:

```bash
uv run opslab sql trade-ag "SELECT * FROM ops.ReplicaCopy"
```

The replica knows what it has been getting since its last start:

```bash
uv run opslab sql sql2 "SELECT local_database_name AS name, internal_state_desc AS state, transferred_size_bytes / 1048576 AS mb, database_size_bytes / 1048576 AS of_mb, start_time_utc AS began FROM sys.dm_hadr_physical_seeding_stats WHERE role_desc = 'Destination'"
```

| The primary's newest attempt | It means |
|---|---|
| SEEDING, and the replica has it too | It is being copied, and `mb` goes up. Let it |
| SEEDING, and the replica does not know about it | It went down in the middle. The primary has not noticed, waits for ever, and makes no other copy for this server |
| FAILED | SQL Server has given up. "Database With Name Already Exists": half a copy from an earlier attempt is in the way |
| FAILED, "Seeding Check Message Timeout" | The replica gave no answer for three minutes. If it has the database, this means nothing |

If nothing is being copied, what is there?

```bash
uv run opslab sql sql2 "SELECT name, state_desc AS state, IIF(group_database_id IS NULL, 'no', 'yes') AS in_the_group FROM sys.databases"
```

**It is ONLINE and in the group, and after five minutes still not synchronizing:** it has missed something that the
primary has thrown away since. SQL Server says nothing about that, and neither RESUME nor a restart brings it back. If
`opslab status` shows another replica that is synchronized, take this copy out of the group. That can take half a
minute:

```bash
uv run opslab sql sql2 --database master "ALTER DATABASE [trade] SET HADR OFF"
```

Now it is RESTORING and belongs to no group, and so is half a copy. If there is one like that, and only then, drop it:

```bash
uv run opslab sql sql2 --database master "DROP DATABASE [trade]"
```

Now order the copy again. MANUAL ends what the primary may still be waiting for, and AUTOMATIC begins anew:

```bash
uv run opslab sql trade-ag --database master "ALTER AVAILABILITY GROUP trade_ag MODIFY REPLICA ON N'sql2' WITH (SEEDING_MODE = MANUAL); ALTER AVAILABILITY GROUP trade_ag MODIFY REPLICA ON N'sql2' WITH (SEEDING_MODE = AUTOMATIC)"
```

## A cluster action failed

The cluster counts failures for each server and stops trying after a while. `pcs status` has the reason behind the
failed action. When it is repaired:

```bash
uv run opslab shell sql1 "pcs resource cleanup ag_cluster-clone"
```

## If it cannot be repaired

A replica that has been away for days keeps the log of the primary from being used again: [log-full](log-full.md). Then
give up on it and build it again: [replace-a-server](replace-a-server.md).
