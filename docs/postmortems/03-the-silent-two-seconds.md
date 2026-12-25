# 03 The silent two seconds

A log backup that was made on a secondary did not have the last **two seconds** before it. A restore to a moment in
these two seconds worked, raised no error, and gave back a database without the last confirmed sales.

## What happened

A test sells something, notes the time, makes a log backup at once, restores to the noted time and compares. The row was
missing. Every step had reported success.

## Why

Log backups are made on a secondary, so that the primary has nothing to do with them. A secondary first gets the log and
then applies it, and `BACKUP LOG` there ends where it has *applied* it, not where it has it. That is a moment behind,
usually less than a second, and up to two were seen here.

The restore is the worse half. `RESTORE LOG … WITH STOPAT` with a time after the end of the last backup is not an error.
SQL Server restores what there is, and says so in a message that nobody reads.

## What has changed

- `bak.WaitForRedo` waits before the backup until the secondary has applied everything that the primary had when the job
  began, and the backup says in its own header up to when it is complete.
- `bak.RestoreCopy` refuses a moment for which no log backup says that it is complete (error 55047 and an explanation),
  instead of coming as close as it can.
- `test_a_copy_is_the_database_as_it_was_at_the_moment` restores to a moment right before the backup, without waiting.
