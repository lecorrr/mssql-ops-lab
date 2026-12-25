# Replication, Integration Services and the warehouse

Two other systems live off the databases that people sell with, and neither may slow them down. The website shows
customers how far their repair is. The warehouse answers questions about months and years.

## Replication to the website

Transactional replication sends two small tables of `service` to the database `web`: the state of each repair order, and
a heartbeat. Only the number and the state of an order leave the group. Names and telephone numbers stay.

```
  service (primary) ──log reader──► distribution (sql4) ──distribution agent──► web (sql4)
```

**A failover may not stop it.** All three replicas are known to the distributor as publishers, and the agents look for
the listener instead of the server that has published (`sp_redirect_publisher`). After a failover the log reader finds
the new primary with its next attempt, within a minute.

**Nor may a replica that is gone.** Replication sends only what is on all replicas already, so that the website never
knows more than the next primary. It would wait for a dead one as well, for as long as it is dead. Trace flag 1448 ends
that: it waits only for those that the group waits for.

**The trade system's database is not published.** The 1C platform builds a table anew when its configuration changes,
and SQL Server does not drop a table that is published.

**Is it working?** Once a minute the primary writes the time into the heartbeat. Its age on the other side is how far
the website is behind. That says more than ten counters of the agents, because it goes the same way as everything else.

Four of the [postmortems](postmortems/README.md) are about replication. It is the part of SQL Server that remembers the
most, in the most places: [the forgotten publication](postmortems/04-the-forgotten-publication.md), [the replication
that only looked fine](postmortems/12-the-replication-that-only-looked-fine.md), [the copy that could not be
dropped](postmortems/08-the-copy-that-could-not-be-dropped.md), [the website that
waited](postmortems/24-the-website-that-waited.md). `uv run opslab replicate` makes everything anew, and is usually
faster than finding out.

## The warehouse

`dwh` on the recovery server has the sales of all shops by item, shop and day, in a columnstore with a partition for
each month. Three packages of Integration Services fill it every five minutes:

| Package | What it does |
|---|---|
| `Dimensions.dtsx` | Items, shops and customers. Something that was renamed has its new name in old reports, too, and something that was deleted stays, with a mark |
| `Sales.dtsx` | The receipts that are new or have changed since the last time. Their old lines go, the new ones come |
| `SupplierPrices.dtsx` | The suppliers' price lists, files in Windows-1251 as Excel saves them here. Lines that make no sense are put aside with the reason. A list in which more than one line out of ten makes no sense is refused as a whole |

- **It reads from a secondary**, so the primary does not notice it.
- **It reads only what is new**, by the `rowversion` of each row. The highest number that is safe comes from the primary
  (`MIN_ACTIVE_ROWVERSION`), because a transaction that is still open has a lower number than one that has finished.
  Then the load waits until the secondary has got that far.
- **A second run changes nothing.** Everything goes into a staging table first, and from there in one transaction.
- **It can be compared.** `uv run opslab verify` adds up both sides, month by month, and so does every drill after which
  the warehouse has to be right. The load itself only checks that every row that was read has arrived.
- **It notices a restore.** After one the numbers begin again earlier, and the load has to start from the beginning:
  [the warehouse that would have skipped sales](postmortems/09-the-skipped-sales.md).

### The packages are code

`uv run opslab ssis` writes the `.dtsx` files from `src/opslab/ssis.py`. Usually packages are drawn in Visual Studio.
But a package that is drawn by hand cannot be compared with yesterday's: its XML changes in a hundred places when one
box is moved. These have the same format and run in the same `dtexec`. **They have not been opened in Visual Studio**,
which needs Windows.

What Integration Services on Linux does not have, and what is done instead:

| Missing on Linux | Here |
|---|---|
| The catalog (`SSISDB`) with its history and parameters | A `.dtsConfig` for each package that only its user can read, and the runs in `ops.Run` |
| SQL Server Agent's job steps for packages | A systemd timer |
| Two packages at the same time. The second one says "another instance is running" | One script runs them one after the other, and a lock keeps out a second one |
| The Lookup transformation is there, but took 4 to 15 seconds for a few thousand rows | Keys are looked up in T-SQL, after the staging table |
| Its own list of authorities, which cannot be added to | The connection is encrypted, and the certificate is not checked. The firewall lets the package talk to these servers only |

On Windows the same packages would be deployed to the catalog and run by the Agent. That has **not been tried here**.

**A helper that never rested.** Integration Services brings a second program that reports usage to Microsoft, and in the
free editions it cannot be switched off. In a container it takes the file cache for memory that is in use. Backups and
restores fill that cache within minutes. From then on the helper tried to give memory back, thousands of times a second
and without end, for 45 to 75 % of a processor. The packages do not care: they need the same 10 to 14 seconds with a
full cache and with an empty one. Now the helper only runs when nobody else wants the processor. The program reads the
limits of cgroup v1, so on a computer with cgroup v2 it should not happen at all. That is a conclusion from its files,
and was not tried.
