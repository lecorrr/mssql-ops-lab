# 09 The warehouse that would have skipped sales

After a restore, the load into the warehouse would have left out new sales. **Without an error, and for ever.**

## What happened

Nothing yet. This was found by asking what each part of the lab remembers about a database, before the drill in which
all three servers are lost, and proven by a test.

## Why

The load reads only what has changed since the last time. It remembers the highest `rowversion` that it has read, a
number that SQL Server counts up with every change in the database. After a restore the database counts on from an
*earlier* number. New sales then get numbers that the warehouse thinks it has read already, and it skips them until the
database has counted past the remembered number.

## What has changed

- The warehouse also remembers the identity of the database's history, `recovery_fork_guid`. It is the same on all
  replicas, and it was still the same after about ten failovers. Every restore gives the database a new one.
- When it has changed, the load reads everything again: `etl.FindStart`. That takes about a minute here.
- `uv run opslab verify` adds up both sides month by month, and so does every drill after which the warehouse has to be
  right. A difference would show there. It is not an alert yet.
