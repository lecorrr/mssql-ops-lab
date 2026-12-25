# The delayed copy is late or held

Alerts: `DelayedCopyBehind`, `DelayedCopyHeld`

`sql4` keeps a copy of each database half an hour behind the present. It is what brings rows back after an UPDATE
without a WHERE: [undo-a-mistake](undo-a-mistake.md).

## It is held

Somebody stopped it at a moment and did not let it go. Ask who still needs it. If nobody does:

```bash
uv run opslab sql sql4 "EXEC bak.ReleaseDelayedCopy N'trade'"
```

## It is late

```bash
uv run opslab sql sql4 "SELECT TOP (5) StartedAt, DatabaseName, Outcome, Detail FROM ops.Run WHERE Task LIKE N'%delayed%' ORDER BY RunId DESC"
```

- **A log backup is missing:** [backup-chain-broken](backup-chain-broken.md) first, then make the copy anew.
- **The trade system's history was made anew** (`opslab load --replace`): for up to ten minutes the copy says that a log
  backup is missing, because it belongs to the database that is gone. The job drops it and makes a new one by itself.
- **Error 3013, "is terminating abnormally":** SQL Server says the reason before that, and only the Agent has kept it.
  The command is below.
- **Somebody has it open for hours:** a restore needs the copy for itself, and the job disconnects readers. If it
  cannot, `SELECT * FROM sys.dm_exec_sessions WHERE database_id = DB_ID(N'trade_delayed')` shows who is there.

The reason of an error 3013:

```bash
uv run opslab sql sql4 "SELECT TOP (3) H.run_date, H.run_time, H.message FROM msdb.dbo.sysjobhistory AS H INNER JOIN msdb.dbo.sysjobs AS J ON J.job_id = H.job_id WHERE J.name = N'dba - delayed copies' AND H.step_id = 1 AND H.run_status = 0 ORDER BY H.instance_id DESC"
```

After a power cut in the middle of a restore nobody has to do anything. The next run notices that there is only half a
copy and makes a new one.

Making it anew takes as long as a restore of the whole database:

```bash
uv run opslab sql sql4 "EXEC bak.DropCopy N'trade_delayed'; EXEC bak.RollDelayedCopies"
```
