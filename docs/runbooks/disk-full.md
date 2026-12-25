# A disk is nearly full

Alert: `DiskNearlyFull`

Less than 5 GB are free, or it will be full within a day if the last hours go on like this. When the disk with the log
is full nobody can write. When a secondary's disk is full, that replica is suspended.

## First

Which folder, and on which server? The alert names both. What is in it:

```bash
uv run opslab sql sql1 "SELECT DatabaseName, FileName, Kind, SizeBytes / 1048576 AS SizeMb FROM mon.DatabaseFile ORDER BY SizeBytes DESC"
```

| Folder | What to do |
|---|---|
| `/sql/log` | The log is not used again. [log-full](log-full.md) has the reasons |
| `/sql/data` | The data has grown. It needs a larger disk. Until then: is there a table that only collects? `EXEC perf.ShowIndexAdvice N'trade'` also lists indexes that nobody reads |
| `/sql/tempdb` | One query sorts or joins far more than it should: `EXEC perf.ShowTopQueries N'trade', N'writes'` |
| `/sql/data`, `/sql/log` on `sql4` | Restored copies that nobody dropped: `SELECT * FROM bak.Copy`, then `EXEC bak.DropCopy` |
| `/var/opt/mssql` | Logs and event files: `EXEC ops.PurgeHistory` |

If the files of the databases do not explain it, there may be some that belong to none:

```bash
uv run opslab sql sql4 "SELECT * FROM ops.StrayFile ORDER BY SizeMb DESC"
```

Such a file is what a restore left when it was cut short, or it is the only copy of a database that somebody has
detached. Find out which before `EXEC master.sys.xp_delete_files` with its path. That one refuses if a database on this
server uses the file after all.

In the lab all servers share the disk of one computer, so the alert comes from all of them at once:

```bash
docker system df
```

The largest part is usually the store with the backups. This deletes what nobody needs any more to go back to any moment
of the last 14 days, and makes the store give the room back to the disk:

```bash
uv run opslab prune
```

## Do not

- Do not delete a `.ldf` file because "the log is only a log". Without it the database does not open.
- Do not shrink data files to win a day. It takes hours, all of it goes through the log to every replica, and it leaves
  every index in pieces.
