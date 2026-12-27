# Somebody changed or deleted the wrong rows

An UPDATE without a WHERE is on all three replicas within milliseconds. What helps is the past: `sql4` keeps a copy of
each database that is half an hour behind, and the store can bring back any moment of the last two weeks.

## First

Stop whoever or whatever is doing it. Then find the moment, in UTC. The audit knows changes of the structure and of
rights, the event session knows long statements:

```bash
uv run opslab sql trade-ag "EXEC perf.ShowIncidents"
```

## Within half an hour: hold the delayed copy

Its next step would bring the mistake to it too. Stop it one second before the mistake, and not less, because the times
in the log come from [another clock](../postmortems/25-the-clock-that-ran-too-fast.md):

```bash
uv run opslab sql sql4 "EXEC bak.HoldDelayedCopy N'trade', '2026-12-24 14:01:59'"
```

If it says that the log is not there yet, the last log backup is older than that moment. The next one comes within five
minutes, and the copy goes to the moment by itself. Or make the log backup now, on a secondary replica, and ask again:

```bash
uv run opslab sql sql2 "EXEC bak.BackupDatabases 'LOG', N'trade'"
```

Now `trade_delayed` on `sql4` can be read as it was. Look for what has to come back:

```bash
uv run opslab sql sql4 "SELECT TOP (20) * FROM trade_delayed.dbo._InfoRg90 ORDER BY _Period DESC"
```

Bring the rows back in a way that spares what was changed correctly since: compare by the key, and only touch rows that
still have the wrong value. The drill does it with 30,000 prices, see `src/opslab/drills/data.py`. In a 1C database
never correct a register by hand. Correct the document and post it again.

When it is done, let the copy go. Until then there is no second chance for the next mistake, and after twelve hours an
alert says so.

```bash
uv run opslab sql sql4 "EXEC bak.ReleaseDelayedCopy N'trade'"
```

## Later than half an hour: restore a copy

```bash
uv run opslab sql sql4 "EXEC bak.RestoreCopy N'trade', N'trade_before', '2026-12-24 14:01:59'"
```

```bash
uv run opslab sql sql4 "EXEC bak.DropCopy N'trade_before'"
```

Drill: `uv run opslab drill bad-update`

<!-- measured: drill bad-update -->
| After | What happened |
| --- | --- |
| 0.0 s | all 30000 prices in the trade system are 1.00 |
| 1.1 s | a log backup with the moment in it is in the store |
| 7.7 s | the delayed copy stands still one second before it |
| 8.2 s | the prices are back, while everybody went on working |
| 20.3 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->
