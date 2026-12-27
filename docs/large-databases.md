# Large databases

With half a gigabyte every command is fast. With a hundred the same commands take minutes, and for that long they keep
the disk busy that people work on. With some thousand the night is over before they are. What helps is always the same:
**do not touch what has not changed.** For that the database has to be cut into pieces, and that is decided when its
tables are made.

The lab's own databases are small. For this page a larger one is made on an instance of its own, measured and thrown
away:

```bash
make big GB=120
```

That needs twice as much free disk as it loads. `GB=20` is done in a quarter of an hour and shows most of it.

The database has one table with the movements of a year. Each month is a partition with a filegroup of its own.
Everything is done twice: the way that everybody begins with, and the way that is left when that takes too long.

<!-- measured: big -->
| Task | The usual way | The way for a large database |
| --- | --- | --- |
| Throw away the oldest month | DELETE, 200,000 rows at a time: 938 s | TRUNCATE of its partition: 0.3 s |
| Rebuild an index while people work | all of it: 236 s | the month that still changes: 52 s |
| Statistics from every row | all of them: 10 s | the month that still changes: 1.0 s |
| Look for damage | DBCC CHECKDB: 156 s | WITH PHYSICAL_ONLY: 62 s |
| Look for damage every night | DBCC CHECKDB: 156 s | DBCC CHECKFILEGROUP of the month that still changes: 17 s |
| Full backup | into one file: 148 s | into four at the same time: 184 s |
| The backup of every night | all of it: 184 s | the month that still changes: 25 s |
| Restore, until people can work | all of it: 472 s | the month that still changes first: 81 s |

- Restore, until people can work: The other months followed within 685 s, while the current one was in use.

421,052,436 rows, 112 GiB, on an instance with 6 GiB of memory. Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

The times say little about another computer. How the two columns relate says more, and it changes with the size: the
left one grows with the database, and most of the right one only with a month.

## Loading and throwing away

- **A month is filled beside the table and then handed over** with `SWITCH`. That takes no time, because no row moves.
  Nobody who works with the table waits for the load. The other direction is the same: `TRUNCATE` of a partition against
  a `DELETE` that writes every row into the log and sends it to every replica.
- **Rows can go into an empty table without each of them being in the log.** But only if SQL Server knows that many are
  coming. With a variable for the number of rows it expected few, and half a million rows wrote 169 MB of log. With a
  constant it was 1 MB.

## Checking for damage

- `DBCC CHECKDB WITH PHYSICAL_ONLY` every night and the whole check once a week, or on a restored copy. A restore drill
  that checks the copy tests the backup, too.
- With filegroups, one a night, and the finished months only now and then.
- **A trap in this version.** As soon as one filegroup is `READ_ONLY`, `DBCC CHECKDB` crashes: an access violation, a
  dump, and error 1823. It was the same in both builds of SQL Server 2022 that the lab has, on Linux. What works is to
  make the snapshot by hand and to check that, or `WITH TABLOCK` when nobody works. `opslab big` does the first. The
  lab's own databases have no such filegroup, partly for this reason.

## Backups

- **Into several files at the same time, if that is faster.** It is when the backup waits for one stream: with a store
  behind a network, or with a disk for each file. Here all of them are on one disk. With 4 threads and 19 GiB, four
  files with larger buffers took 29 s instead of 39 s. With 24 threads and 112 GiB they took 184 s instead of 148 s. So
  it has to be measured. The store sets a limit of its own: one file can have 10,000 pieces of at most 20 MB, so with S3
  a backup above 200 GB *has* to go into several files.
- **What is finished is saved once.** A month that is over becomes `READ_ONLY`. After one backup of it, the nightly one
  only has to have the filegroups that still change (`READ_WRITE_FILEGROUPS`).
- **Without filegroups there are differential backups.** They have what has changed since the last full one, wherever
  that is. SQL Server 2022 cannot make them on a secondary, so they are work for the primary.

## Restoring

"How long until everything is back?" is the wrong question. The right one is: how long until people can work?

With filegroups the current month comes first, and people work with it while the others follow
(`RESTORE … WITH PARTIAL`). It asks for some practice:

- It has its price. Each of the other months is a restore of its own and reads the same backup from the beginning. With
  19 GiB all of them together took 163 s, and everything at once 26 s.
- The finished months have to be `READ_ONLY`, or they need every log backup since.
- As long as months are missing, SQL Server has to know *before* it runs a query that it does not need them. A
  comparison with a date that is written as text fails with error 679. With a value of the right type, or with
  `OPTION (RECOMPILE)`, it works. A program that was never tried like this will be surprised, so it has to be tried.

## In an availability group

- A new replica gets the database from the primary by itself (automatic seeding). Microsoft's own example is five
  terabytes over a gigabit network: more than eleven hours. The other way is to restore a backup on the new server first
  and let the group send only the rest.
- The replicas repeat every rebuild of an index. An index of 50 GB is 50 GB of log for each of them. One partition at a
  time keeps that within limits, and so does the question whether it is needed at all.

## If it is a 1C database

The platform makes its tables itself, and they are not cut into months. Whoever cuts them with SQL has to expect that
the next update of the configuration puts them together again. What is left is a lot all the same: backups into several
files and differential ones, `PHYSICAL_ONLY`, statistics only where they are behind, old years moved into another
database by the platform's own means, and a second server for reports. See [1c.md](1c.md).
