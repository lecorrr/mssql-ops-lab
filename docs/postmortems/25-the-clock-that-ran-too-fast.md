# 25 The clock that ran too fast

After a power cut one of the four servers came back with a wrong clock. **Ten seconds took 6.3 seconds there.** There
was nothing in its log, no alert fired, and everything seemed to work.

## What happened

Two tests failed that had never failed before, on a lab whose servers had lost their power a few minutes earlier. One
restored a database to the moment right after a change, and the change was missing. The other waited for 31 seconds, and
a log backup that is due after 30 was not due yet. Each looked like a coincidence.

The backups were still in the store, so the restore could be done again, each time to another moment. The change
appeared 0.3 seconds later than it had been made, if one believed the server's own `SYSDATETIME()`. So there had to be a
second clock:

| | The three replicas | `sql4` |
|---|---|---|
| `WAITFOR DELAY '00:00:10'` | 10.0 s | 6.3 s |
| `ms_ticks` during one second | 1,000 | 1,641 |
| `GETDATE()` minus `SYSDATETIME()` | -8 to 5 ms | 0 to 387 ms. It runs ahead, stands still until the time has caught up, and runs ahead again |

## Why

`SYSDATETIME()` asks the computer. `WAITFOR`, `GETDATE()` and the times in the transaction log come from ticks that SQL
Server counts itself. How fast they come is settled during its start, and stays like that until the next one.

A look at the clocks after many starts showed that this was no accident, on a computer with four processors:

| How SQL Server was started | Starts | More than 10 % wrong |
|---|---|---|
| On all four servers at the same moment | 68 | 23 |
| Three seconds apart | 80 | 3 |
| On one server, while the others work | 15 | 0 |

All of them ran too fast, one of them more than twenty times, and none too slowly. That fits a SQL Server that measures
the processor's clock with another one and is interrupted between reading the two, because its neighbours want the
processor as well. Microsoft's documentation does not mention it, so this is the likeliest reason and not a proven one.
A server that has a computer to itself has no such neighbours.

## How it was missed

`make verify` and the alerts ask SQL Server how it is, and it did not know. The tests waited 20 ms where they needed
more, and mostly a wrong clock was on a server where nobody waited for anything.

## What has changed

- Servers that were switched off start three seconds apart.
- `make up`, `make start` and every drill let each server count for a second, and one that is more than 10 % wrong
  starts once more: `src/opslab/clocks.py`.
- `make verify` names a server whose clock is wrong, whoever has started it.
- The tests that restore to a moment leave 100 ms on both sides of it, and not 20.
- [Undo a mistake](../runbooks/undo-a-mistake.md) always said to stop a whole second before it. Now it also says why.
