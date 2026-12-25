# 06 The slow return

After every planned move of the primary, the old primary was missing for **almost three minutes**. In that time one more
failure would have stopped all sales.

## What happened

The move itself took 34 seconds. But then the old primary stayed in the state `REVERTING` for more than two minutes, for
a database of 0.6 GB and a load of 20 sales a second. A small database beside it was back after two seconds.

## Why

A server that stops being the primary may have written pages to its data files that the others have not confirmed. To be
a secondary it goes back to the last point that is surely the same, and that is its last *checkpoint*. Every page that
has changed since then is fetched from the new primary, one at a time, 5 to 22 ms each. Here that was 123 MB of log.

SQL Server aims at a checkpoint about once a minute. How much has changed since the last one is a matter of luck and of
the load.

## What has changed

- `opslab move` makes a checkpoint in every database of the group right before the move. Until all three replicas had
  everything again it took **44 seconds instead of 162**.
- The move after a rolling update does the same: [move-the-primary](../runbooks/move-the-primary.md).
- `make stop` makes one too, because the cluster often chooses another primary at the next start. In four such starts
  all three replicas had everything 22 to 32 seconds after there was a primary. Without the checkpoint it was 41 to 177
  seconds, in three starts.
- After a failure nobody can make a checkpoint first. So the return of a server after a power cut can take minutes, and
  the page [replica-not-synchronized](../runbooks/replica-not-synchronized.md) says so.
