# A test restore did not work

Alert: `RestoreDrillFailed`

Once a week `sql4` restores a database from the store to a moment, checks it with `DBCC CHECKDB`, and drops it again.
That did not work. Until the reason is known, treat it as if there were no backup.

## First

```bash
uv run opslab sql sql4 "SELECT TOP (5) DatabaseName, StartedAt, AskedFor, Error FROM bak.Drill ORDER BY DrillId DESC"
```

Error 3013, "is terminating abnormally", is only the end of what SQL Server has said. The Agent has kept the beginning,
and that is the reason:

```bash
uv run opslab sql sql4 "SELECT TOP (3) H.run_date, H.run_time, H.message FROM msdb.dbo.sysjobhistory AS H INNER JOIN msdb.dbo.sysjobs AS J ON J.job_id = H.job_id WHERE J.name = N'dba - restore drill' AND H.step_id = 1 AND H.run_status = 0 ORDER BY H.instance_id DESC"
```

| The reason is | What to do |
|---|---|
| a missing log backup, error 55055 or 55047 | [backup-chain-broken](backup-chain-broken.md) |
| consistency errors | The damage is in the backup, so it was in the database: [damaged-page](damaged-page.md) on the server that made it, today |
| space on the disk | [disk-full](disk-full.md) on `sql4` |
| a certificate or key | `sql4` cannot open what the others encrypt. `uv run opslab servers` gives it the certificate again |

## Then

When it is repaired, prove it. The alert ends with the next drill that works:

```bash
uv run opslab sql sql4 "EXEC bak.RestoreDrill N'trade'"
```
