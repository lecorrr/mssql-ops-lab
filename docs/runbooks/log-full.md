# A log cannot be used again

Alert: `LogNotReused`

The log is a ring. A part of it is free again when it has been backed up, every replica has it, replication has read it,
and no open transaction needs it. One of these does not happen, so the file grows.

## First

SQL Server knows which one it is:

```bash
uv run opslab sql trade-ag "SELECT name, log_reuse_wait_desc AS waits_for FROM sys.databases WHERE database_id > 4"
```

| It waits for | What to do |
|---|---|
| LOG_BACKUP | [backup-too-old](backup-too-old.md) |
| AVAILABILITY_REPLICA | A replica is away or slow: [replica-not-synchronized](replica-not-synchronized.md). If it stays away longer than the disk lasts: [replace-a-server](replace-a-server.md) |
| REPLICATION | The log reader does not read: [replication-behind](replication-behind.md) |
| ACTIVE_TRANSACTION | Somebody began and did not end: [blocking](blocking.md) |
| ACTIVE_BACKUP_OR_RESTORE | A full backup is running. Wait |
| CHECKPOINT, NOTHING | It is over. The next log backup frees it |

How much is in use now:

```bash
uv run opslab sql trade-ag "SELECT * FROM mon.DatabaseLog"
```

## Afterwards

The file stays as large as it has become. That does no harm if the disk has room. Make it smaller only if it grew far
beyond its normal size, once, with `DBCC SHRINKFILE`, and never in a job.
