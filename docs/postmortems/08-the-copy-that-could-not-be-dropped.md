# 08 The copy that could not be dropped

Half an hour after replication had been set up, the delayed copy of the same database could not be dropped any more:
error **3724**, "it is being used for replication".

## What happened

The recovery server keeps a copy of each database that stays some time behind. When it has to be made anew, the old one
is dropped first. That had worked all day. Then it failed, on a server that publishes nothing.

## Why

The mark "this database is published" is in the database itself. The copy rolls forward, and 30 minutes after somebody
had published the original, the copy reached that moment and got the mark too. SQL Server does not drop a database that
is published. And the usual way to remove the mark needs a database that can be written to, which a standby copy is not.

So a restore drill can work for months and fail for the first time half an hour after somebody else's change.

## What has changed

- `bak.DropCopy` ends the standby state of such a copy first (`RESTORE DATABASE … WITH RECOVERY`). That removes the
  mark, takes 1.5 seconds, and then the copy can be dropped.
- `test_a_copy_of_the_published_database_can_be_dropped` does it in both states that a copy can be in.
- The same mark is why the distributor is not removed with `sp_dropdistributor`: it stumbles over the copy, too. See
  `db/replication/forget.sql`.

## And the one that could not be made

Much later somebody typed the command that makes such a copy anew, in the same minute in which the job began. The job
found a database with the right name, had nothing to ask it because the restore was still going on, and wrote down:
succeeded, at 15:38. It was 18:40.

That time the restore came to its end, and the copy was good. But a copy whose restore is cut short stays as it is, and
a power cut is enough for that. Trying it showed three more faults, one behind the other:

- The job took half a copy for a whole one, and wrote "succeeded" every five minutes, for ever.
- When the half copy was dropped, SQL Server left its files on the disk, as large as those of the real database, and in
  no list.
- From then on every restore failed, because there were files with its names. The error that was written down was
  "RESTORE DATABASE is terminating abnormally". SQL Server says the reason before that, and a `CATCH` block only sees
  the last error.

What has changed since:

- Whoever works on a copy holds a lock, from the first look at it until the end.
- A copy that does not know which log comes next is made anew by the next run.
- `bak.DropCopy` deletes the files, and `ops.StrayFile` lists those that belong to no database.
- A bare `THROW` passes on all errors, and the history of the Agent's job has them. The log of the runs says so, and the
  pages have the command.
- A copy that is held at a moment stops there, even if the job had begun to move it before.
- The restore drills had the same hope in them. The row with the result was written at the beginning, and it had no
  error in it yet. A drill that a power cut had stopped would have stood there as a good one until the next week. Now
  the row is written at the end.
