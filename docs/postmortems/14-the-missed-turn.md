# 14 The log backup that waited for its turn

[Backups](../backups.md) promises that at most five minutes of work are lost if all three servers burn down. One evening
the newest log backup of `trade` was **25 minutes** old. Nothing was broken, and for all that time the promise was not
kept.

## What happened

Outage drills ran one after the other. The log backups ran at every full five minutes, at 11:45, 11:50, 11:55, 12:00 and
12:05, and each time a failover was going on or had just been. A log backup on a secondary needs the primary's word for
where the log ends, so without a primary it fails. The next try came five minutes later, and by then the next drill had
begun.

## Why

One schedule did two things. It said how often there has to be a log backup, and it was also the only moment at which
one could be made. So a failure did not cost the minute that a failover takes, but another five. It does not take an
evening full of drills for that. One failover at the wrong second doubles what can be lost.

A turn could be missed without any failure, too. Each server asks for itself whether it is the one that is preferred for
backups. If that changes at the full five minutes, it can be nobody.

## How it was noticed

By the alert `BackupTooOld`, after 22 minutes. Nobody looked at it, because drills cause alerts all the time. It was
found again only when the delayed copy got stuck in the same part of the log, for another reason: it asked for the
headers of the backups from the last but one full backup on, and stood further back itself. All files were there, and
the message said that one was missing.

## What has changed

- The job asks every minute whether a log backup is due. How often that is stands in one place only, `bak.Policy`. A log
  backup that failed stays due, and whichever server is preferred by then makes it.
- In 80 minutes with 34 failovers, one after the other, the longest time between two log backups was six minutes.
- The alert comes when the newest log backup is ten minutes old, and not 22.
- The delayed copy asks for the headers from where it stands itself.
- `test_the_job_makes_a_log_backup_when_one_is_due_and_not_before` and
  `test_the_delayed_copy_gets_past_full_backups_on_a_server_that_has_read_nothing_yet` keep both from coming back.
