# Somebody waits for a lock

Alerts: `Blocked`, `OldTransaction`, `Deadlocks`

## First

The line with Level 0 waits for nobody, and everybody below it waits for that one:

```bash
uv run opslab sql trade-ag "SELECT Level, SessionId, State, OpenTransactions, IdleS, WaitedMs, Program, HostName, Statement FROM perf.BlockingNow ORDER BY HeadId, Level"
```

| Level 0 is | It means |
|---|---|
| sleeping, with an open transaction | A program began something, and has not ended it. It may be waiting for a person who went to lunch. It will not end by itself |
| running | It works. How long does it still need? See `slow` |
| suspended, waiting for a disk or a replica | It is slow itself, see [slow](slow.md) |

Ask whose it is: the program and the computer are in the line. If nobody can end it, end the session. What it has done
since its BEGIN is taken back, and that can take as long as it has worked so far:

```bash
uv run opslab sql trade-ag "KILL 71"
```

## What was it an hour ago?

Waits of more than five seconds and all deadlocks are written down with both statements:

```bash
uv run opslab sql trade-ag "EXEC perf.ShowIncidents @Since = '2026-12-24 09:00', @Kind = 'blocked'"
```

```bash
uv run opslab sql trade-ag "EXEC perf.ShowIncidents @Kind = 'deadlock'"
```

## Deadlocks

SQL Server has already solved each of them: one of the two got error 1205 and has to try again. A few on a busy day are
normal. Many mean that two pieces of code lock the same things in a different order, or that an index is missing and
they lock far more than they need. The two statements in the list are the ones to look at.

## Afterwards

- Readers should not wait for writers at all: `SELECT name, is_read_committed_snapshot_on FROM sys.databases` has to say
  1 for `trade` and `service`. If not: [settings-changed](settings-changed.md).
- A transaction must not be open while somebody is asked a question.
