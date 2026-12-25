# Backups

How much may be lost, where the backups are, how anybody knows that they can be restored, and why some simple things are
not done in the simple way.

## What is promised

`bak.Policy` has one line for each database. `trade` and `service` are the ones the company stands still without.

| Database | Log | Full | Delayed copy | Because |
|---|---|---|---|---|
| `trade`, `service` | every 5 minutes | every night | 30 minutes behind | Five minutes of sales can be typed in again from the receipts. A day cannot |
| `dwh` | none | once a week | none | It can be loaded again from `trade` |
| `dba`, `master`, `msdb` of each server | none | every night | none | Logins, settings, jobs and the history of the runs |

So a mistake can be undone to the second, and if all three servers burn down, up to five minutes of work are gone. When
the newest log backup in the store is ten minutes old, somebody is called. A database that nobody has put into the
policy is an alert too, and not a surprise.

There are no differential backups. A full one takes seconds here, and each kind of backup is one more thing that a
restore at three in the morning can get wrong. From some hundred gigabytes on that is different:
[large-databases.md](large-databases.md).

## Where they go

Into a store that speaks S3, on a server of its own. SQL Server 2022 writes there directly
(`BACKUP … TO URL = 's3://…'`), so no script has to copy files from a disk that may have died meanwhile. SeaweedFS plays
the store here. In a company it would be in another building.

- **On a secondary.** The primary only serves its users. The log backups of all three replicas are one chain, whoever
  made them, so a failover does not break it.
- **Encrypted before they leave the server**, with a certificate that is in `secrets/`. Whoever loses that certificate
  loses every backup. A copy of `secrets/` belongs on another disk, and not beside the backups.
- **Nobody can delete them early.** The servers' key to the store can add files and read them. The operator's key can
  delete, but a file is locked for a day against everybody (`COMPLIANCE`). Somebody who takes over a server, or a
  program that encrypts everything it finds, cannot destroy the backups. In a company the lock would last as long as the
  backups are kept. A lock is worth as much as the door behind it: [the store's back
  door](postmortems/18-the-stores-back-door.md).
- **Old ones go by what is still needed, not by age.** `uv run opslab prune` keeps every moment of the last 14 days. A
  rule "delete after 14 days" in the store would be simpler, and two weeks after the backups have silently stopped it
  would delete the last good one.

## How anybody knows that they are good

| When | What | Alert |
|---|---|---|
| Right after a full backup | The whole file is read back out of the store (`RESTORE VERIFYONLY`, with checksums) | `BackupTooOld` |
| Every five minutes | The list of files is compared with their log sequence numbers. A missing log backup shows here, not at the restore | `BackupChainBroken` |
| Every five minutes | The delayed copy restores each log backup | `DelayedCopyBehind` |
| Every week | **A restore drill:** a moment is chosen at random and restored to. The copy has to prove that it is that moment, pass `DBCC CHECKDB`, and its books have to be right. Then it is dropped | `RestoreDrillFailed` |

`VERIFYONLY` proves that a file can be read. Only a restore proves that a database comes out of it. The drill also
writes down how long it took, and that is the only honest answer to "how long would a restore take":

```bash
uv run opslab sql sql4 "SELECT TOP (5) DatabaseName, AskedFor, RestoreMs, CheckMs, Error FROM bak.Drill ORDER BY DrillId DESC"
```

## Four ways back

| What happened | Way back | Page |
|---|---|---|
| Somebody changed the wrong rows less than half an hour ago | Hold the delayed copy one second before it, and bring the rows back while people work | [undo-a-mistake](runbooks/undo-a-mistake.md) |
| The same, but yesterday | `bak.RestoreCopy` to that second, under another name | the same |
| One server is gone | Nothing to restore. The others go on | [replace-a-server](runbooks/replace-a-server.md) |
| All three are gone | New servers from this repository, and the databases from the store | [all-servers-gone](runbooks/all-servers-gone.md) |

Nobody has to know which files are needed. `bak.Chain` finds them from the list and the headers in the store, on a
server that has never seen the ones that made them. `msdb` of a dead server cannot help.

What the last one looks like, with a clock:

<!-- measured: drill all-lost -->
| After | What happened |
| --- | --- |
| 0.0 s | the three servers are gone, about 20 s after the last log backup |
| 18.2 s | three new servers have an address and nothing else |
| 214.6 s | SQL Server and the cluster are installed, and the group is empty |
| 233.8 s | the databases are back: service as it was at 21:19:02, trade as it was at 21:19:35 |
| 233.8 s | people can work |
| 271.7 s | all three replicas have everything again |
| 329.2 s | the website's copy of the orders is up to date |
| 387.0 s | the warehouse has read everything and agrees with the trade system |
| 394.2 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-24 with 4 threads, 16 GiB of memory.
<!-- end -->

## What was not obvious

- A log backup made on a secondary can lack the last two seconds, and nothing says so: [the silent two
  seconds](postmortems/03-the-silent-two-seconds.md).
- A log backup that falls into a failover fails. If the next try only comes five minutes later, the promise is broken
  without anybody having done anything wrong: [the log backup that waited for its
  turn](postmortems/14-the-missed-turn.md).
- Two log backups of one database at the same moment on the same secondary: SQL Server lets one of them fail (error
  35295). So they take turns. Two full backups get along with each other.
- `RESTORE LOG … STOPAT` with a time after the end of the last backup is not an error. It restores what there is.
- The first log backup after a restore can begin in the old history of the database and end in the new one: [the log
  backup that was there and was not used](postmortems/05-the-unused-log-backup.md).
- A log backup that somebody makes by hand "just to be safe" takes that part of the log out of the chain. The rest of
  the day cannot be restored without that file: [backup-chain-broken](runbooks/backup-chain-broken.md). For a quick copy
  there is `COPY_ONLY`.
- In a store with locks, a file that is deleted without naming its version is only hidden. The store says that all went
  well, and the room stays taken. `opslab prune` did just that at first.
- `BACKUP` sends two errors, the reason and "terminating abnormally". `TRY … CATCH` sees only the second. That is why
  there is no `TRY` around it in `bak.BackupDatabases`.
