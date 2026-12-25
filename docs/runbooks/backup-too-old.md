# There is no fresh backup

Alert: `BackupTooOld`

The store itself was asked, not the servers. So the newest file is really that old, whatever the jobs say. If the
servers were lost now, everything since then would be lost too.

## First

One database or all of them? One server's or everybody's?

```bash
uv run opslab status
```

Then make one by hand and read the error. On a secondary replica, where the job would do it:

```bash
uv run opslab sql sql2 "EXEC bak.BackupDatabases 'LOG', N'trade'"
```

| Answer | What to do |
|---|---|
| It works | The job does not run: [job-failed](job-failed.md) |
| Operating system error, certificate, or no connection | The store. `docker compose ps s3`, then `docker compose logs --tail 50 s3` |
| Access denied | Its key: `SELECT name, create_date FROM sys.credentials` on that server, and `uv run opslab servers` to set it again |
| Error 4208, "recovery model is SIMPLE" | Somebody changed it: [settings-changed](settings-changed.md), then [backup-chain-broken](backup-chain-broken.md) |
| Error 4214, "no current database backup" | A log backup needs a full one before it: [backup-chain-broken](backup-chain-broken.md) |

What the jobs have written down:

```bash
uv run opslab sql sql2 "SELECT TOP (10) StartedAt, Task, DatabaseName, Outcome, Detail FROM ops.Run WHERE Task LIKE N'backup%' ORDER BY RunId DESC"
```

## If the backups work and the alert stays

The list is read from the store by `sql4` once a minute:

```bash
uv run opslab shell sql4 "journalctl --unit backup-catalog.service --lines 20 --no-pager"
```

## Meanwhile

Without log backups the log of the database cannot be used again and grows: [log-full](log-full.md).
