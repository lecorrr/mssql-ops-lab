# A job did not run

Alert: `JobOverdue`

The alert does not ask whether a job failed but when it last succeeded. So it also comes when the SQL Server Agent does
not run at all, or when somebody has switched the job off.

## First

What do the last runs say? Every task of the toolbox writes down what it did, for each database:

```bash
uv run opslab sql sql2 "SELECT TOP (20) StartedAt, Task, DatabaseName, Outcome, Detail FROM ops.Run WHERE Outcome <> 'succeeded' ORDER BY RunId DESC"
```

If there is nothing, ask the Agent:

```bash
uv run opslab sql sql2 "SELECT TOP (20) J.name, H.run_date, H.run_time, H.run_status, H.message FROM msdb.dbo.sysjobhistory AS H INNER JOIN msdb.dbo.sysjobs AS J ON J.job_id = H.job_id WHERE J.name LIKE N'dba%' ORDER BY H.instance_id DESC"
```

If that is empty too, the Agent does not run. On Linux it is a part of SQL Server and is switched on in `mssql.conf`:

```bash
uv run opslab shell sql2 "grep -A2 sqlagent /var/opt/mssql/mssql.conf"
```

## Then

Repair the cause, and run the job once by hand. It ends the alert, and it proves the repair:

```bash
uv run opslab sql sql2 "EXEC msdb.dbo.sp_start_job @job_name = N'dba - statistics'"
```

If somebody has changed or deleted a job, this puts back all of them:

```bash
uv run opslab sql sql2 "EXEC ops.EnsureJobs"
```

| Job | If it stays off |
|---|---|
| log backups | More work is lost after a disaster, and the log grows. [backup-too-old](backup-too-old.md) |
| full backups | A restore has to go through more log and takes longer |
| integrity | Damage is found late, perhaps after the last good backup is gone |
| statistics, indexes | Queries become slower, slowly |
| heartbeat | Nobody notices when replication stops |
| performance snapshot | No answer to "what was it at ten o'clock?" |
| restore drill | Nobody knows whether the backups can be restored |
