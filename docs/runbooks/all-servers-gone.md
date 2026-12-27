# All three servers are gone, with their disks

What is needed: the store with the backups, the folder `secrets/`, and this repository. Without `secrets/` the backups
cannot be opened by anybody.

## First

Is it really all three, and really the disks? A power cut looks the same for the first minutes. If one of them still has
its disk, [two-servers-gone](two-servers-gone.md) loses nothing, and this page does.

Then look at what the store has:

```bash
uv run opslab sql sql4 "SELECT DatabaseName, BackupType, AgeS, Files FROM mon.NewestBackup ORDER BY DatabaseName, BackupType"
```

Everything after the last log backup is lost. That is up to five minutes of sales. Say so now, so that the shops can
keep the receipts of that time.

## Bring everything back

```bash
uv run opslab recover from-store
```

It begins only if the store has a full backup of both databases, because it throws away what is left of the old servers.
Then it makes three new ones, installs SQL Server and the cluster, restores the databases on the first one to the last
moment that the store has, and gives the other two their copies. People can work as soon as the databases are open on
the first one. After that the website's copy and the warehouse are started again from the beginning, because the history
that they remember ended with the old servers.

If `sql4` is gone as well, begin with the same command. It reads the list of the backups from the store itself, and
takes the newest build of SQL Server that this repository has, because nobody can say which one was running. People can
work. Only then does it stop, because the website's copy and the warehouse are on `sql4`. This builds that server, and
both of them on it:

```bash
uv run opslab replace sql4
```

**Not `opslab up`.** That builds a lab for people who have none, with new databases. If the store has backups of
databases that no server has, it refuses: from then on the newest backups would be those of the new, empty ones.

## Afterwards

- Have the shops enter the missing sales. The moment that each database has reached is in the output.
- Check that the totals agree: `uv run opslab verify`

Drill: `uv run opslab drill all-lost`. Here nearly all the time goes into the installation, because the databases have
less than a gigabyte. With a hundred, and a store in another building, it would be the other way round.

<!-- measured: drill all-lost -->
| After | What happened |
| --- | --- |
| 0.0 s | the three servers are gone, about 20 s after the last log backup |
| 7.2 s | three new servers have an address and nothing else |
| 105.0 s | SQL Server and the cluster are installed, and the group is empty |
| 107.7 s | the databases are back: service as it was at 20:44:21, trade as it was at 20:45:22 |
| 107.7 s | people can work |
| 126.8 s | all three replicas have everything again |
| 161.1 s | the website's copy of the orders is up to date |
| 174.2 s | the warehouse has read everything and agrees with the trade system |
| 181.3 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->
