# It works, but slowly

Alerts: `SlowDisk`, `NoMemoryForQueries`. Or a telephone call.

"Everything is slow" is nearly always one of four things: people wait for each other, one query does far too much work,
a disk has become slow, or something else runs at the same time. Find out which one before changing anything.

## First: is somebody waiting for a lock?

```bash
uv run opslab sql trade-ag "SELECT Level, SessionId, WaitedMs, WaitType, IdleS, Program, Statement FROM perf.BlockingNow ORDER BY HeadId, Level"
```

If there are rows: [blocking](blocking.md).

## What did the server wait for?

Counters are written down every minute, so this also works for this morning. The times are UTC:

```bash
uv run opslab sql trade-ag "SELECT TOP (10) * FROM perf.WaitsBetween('2026-12-24 10:00', '2026-12-24 10:10') ORDER BY WaitMs DESC"
```

| Most of it is | Look at |
|---|---|
| HADR_SYNC_COMMIT | The slower one of the other two replicas, its disk and the network to it. Every commit waits for it |
| WRITELOG | The primary's own disk with the log |
| PAGEIOLATCH | Reading from the disk. A query reads too much, or the memory is too small for what is being read |
| LCK | [blocking](blocking.md), it was over by the time you looked |
| CXPACKET, CXCONSUMER, SOS_SCHEDULER_YIELD | Processors. A large query runs, see below |
| RESOURCE_SEMAPHORE | Memory for sorting and joining. A query wants too much of it, often because of old statistics |

## Which query is it?

By duration, cpu, reads, writes or executions, in the last hours:

```bash
uv run opslab sql trade-ag "EXEC perf.ShowTopQueries N'trade', N'reads', @HoursBack = 2"
```

Was it fast yesterday? Then compare the time before and after the moment when it began. If the plan has changed, that is
the reason:

```bash
uv run opslab sql trade-ag "EXEC perf.ShowRegressedQueries N'trade', '2026-12-24 10:00'"
```

The old plan can be brought back at once, and that buys the time to look for the cause. The numbers are the QueryId and
the PlanBefore of the line above:

```bash
uv run opslab sql trade-ag --database trade "EXEC sys.sp_query_store_force_plan @query_id = 1234, @plan_id = 5678"
```

What to do about the cause is in [performance.md](../performance.md), each with numbers from before and after.

## Is it the disk?

```bash
uv run opslab sql trade-ag "SELECT * FROM perf.FileUseBetween('2026-12-24 10:00', '2026-12-24 10:10') ORDER BY MsPerWrite DESC"
```

More than 5 ms for a write to the log or 20 ms for a read of data is slow for an SSD. Who else uses the same disk? A
backup, a virus scanner, another virtual machine?

## Do not

- Do not restart SQL Server. It helps for as long as its memory is empty, and it deletes the counters that knew why.
- Do not clear the plan cache of the whole server. If one plan is bad, that one can be replaced.
