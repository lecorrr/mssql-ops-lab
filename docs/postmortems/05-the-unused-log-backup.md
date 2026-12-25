# 05 The log backup that was there and was not used

After a database had come back from a backup, the first log backup after that did not count. A later restore would have
**ended at the full backup before it**, although every file was there.

## What happened

The alert `BackupChainBroken` went off after a drill in which all three servers were lost. It said that a log backup was
missing. All files were in the store, and their log sequence numbers followed each other without a hole.

## Why

Each `RESTORE … WITH RECOVERY` gives a database a new history: a recovery fork with an identity of its own. A log backup
usually belongs to one fork. But the first one after a restore can begin in the old history and end in the new one, if
nobody has made a log backup in between. Its header then has two different identities (`FirstRecoveryForkID` and
`RecoveryForkID`) and says where the one turns into the other (`ForkPointLSN`).

The procedure that finds the next file for a restore had asked for a file that begins in the *same* history as the full
backup. This file did not.

## What has changed

- The list of the backups keeps the point where the history turns. `bak.NextLog` takes a file for the part before that
  point if its beginning fits, and for the part after it if its end does.
- `test_a_lost_database_comes_back_and_its_next_backups_can_be_restored_too` makes such a file and restores through it.
- It was the alert that found this, not a restore. The chain of every database is checked every five minutes, without
  restoring anything: [backup-chain-broken](../runbooks/backup-chain-broken.md).
