# A log backup is missing

Alert: `BackupChainBroken`

Log backups are a chain: each one continues where the last one ended. One of them is not in the store. Everything up to
the hole can be restored, nothing after it. Usually somebody made a log backup by hand, to a disk of their own, or
switched the recovery model to SIMPLE and back.

## First

Start a new chain. That ends the danger in a minute, and the reason can wait. The check says which database it is:

```bash
uv run opslab sql sql4 "EXEC bak.CheckChains"
```

On a secondary replica:

```bash
uv run opslab sql sql2 "EXEC bak.BackupDatabases 'FULL', N'trade'; EXEC bak.BackupDatabases 'LOG', N'trade'"
```

## Then

Who was it? The server that made the backup knows, so ask all three:

```bash
uv run opslab sql sql1 "SELECT TOP (20) B.backup_start_date AS made_at, B.user_name AS who, B.type, M.physical_device_name AS file_name FROM msdb.dbo.backupset AS B INNER JOIN msdb.dbo.backupmediafamily AS M ON M.media_set_id = B.media_set_id WHERE B.database_name = N'trade' AND B.is_copy_only = 0 AND M.physical_device_name NOT LIKE N's3:%' ORDER BY B.backup_set_id DESC"
```

If that file still exists, keep it. It is the missing piece, and with it every moment can be restored after all.

Whoever needs a copy now and then should take a full backup with `COPY_ONLY`, which leaves the chain alone. Or
`EXEC bak.RestoreCopy` on `sql4`, which needs no backup at all.
