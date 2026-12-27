# Performance

How to find out why something is slow, and five slow things with their repair, each measured before and after. If
somebody is waiting right now, begin with the page [slow](runbooks/slow.md).

## Know what is normal

"Slow" means slower than usual. So the usual has to be written down before anybody asks for it.

- Every minute a job writes down what the server waited for and how much each file was read and written:
  `perf.TakeSnapshot`. SQL Server itself only counts since its last start.
- `perf.WaitsBetween` and `perf.FileUseBetween` say what happened between two moments, also in the past two weeks.
- The Query Store is on in every database. It keeps the plans and times of each query, by the hour.
  `perf.ShowTopQueries` lists the most expensive ones by time, processor, reads, writes or number.
- `perf.ShowRegressedQueries` compares the time before and after a moment, and says whether the plan is another one.
- Whoever waits for a lock for more than five seconds is written down, together with the one who holds it. So is every
  deadlock: `perf.ShowIncidents`.
- `perf.ShowIndexAdvice` lists the indexes that SQL Server missed, and those that nobody reads. It is a list to think
  about, not one to carry out.

## Five cases

```bash
uv run opslab case sniffing
```

Each case restores the trade system's database from its backups to the recovery server, under another name. It measures,
repairs, measures again, and throws the copy away. Nobody who works is slowed down.

The copy fits into memory, so the times are those of the processor alone. The number of pages says more: it hardly
depends on the computer, and if the database does not fit into memory, that is what the disk has to deliver. A page has
8 KB.

### An index is missing

How did one item sell, month by month? The register of sales is sorted by time, because that is how it is written and
how most reports read it. For one item SQL Server has to read all of it.

<!-- measured: case missing-index -->
|  | Time | Pages read |
| --- | --- | --- |
| without the index | 32 ms | 8,128 |
| with it | 0.6 ms | 321 |

- making the index took 0.5 s
- it needs 33 MB, and every sale has to be written into it too

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

The index begins with the item, then the time. It is what the 1C platform makes when somebody ticks "Index" at a
dimension of the register, and that is the way to make it: in the configuration, not in SQL. An index that the platform
does not know can be gone after the next change of the configuration, when the platform builds the table anew.

It is not free. It takes space in memory and in every backup, and each sale is written into it, too. For a report that
somebody runs once a month it would be the wrong answer.

### A calculation around a column

A 1C database can keep its dates 2000 years ahead: 2026 is stored as 4026. Somebody who writes a report directly in SQL
takes these years off, and does it in the WHERE clause:

```sql
-- reads everything
WHERE DATEADD(YEAR, -2000, _Period) >= @Day AND DATEADD(YEAR, -2000, _Period) < DATEADD(DAY, 1, @Day)
-- reads one day
WHERE _Period >= DATEADD(YEAR, 2000, @Day) AND _Period < DATEADD(DAY, 1, DATEADD(YEAR, 2000, @Day))
```

<!-- measured: case function-on-column -->
|  | Time | Pages read |
| --- | --- | --- |
| the years are taken off every date in the table | 127 ms | 8,128 |
| they are added once, to the date that is asked for | 0.8 ms | 55 |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

The result is the same. But an index is sorted by what is *stored*. If the column is inside a calculation, SQL Server
has to do that calculation for every row before it knows whether it wants the row. The rule for every query: calculate
with the value that is asked for, and leave the column alone.

### Fast yesterday, slow today

Nine receipts out of ten have no name on them. They belong to a customer called "Роздрібний покупець", retail customer.
The rest belong to a few hundred companies. The query is the same for all: number and sum of the receipts of one
customer.

SQL Server makes one plan when the query comes for the first time, for the customer who happens to be first, and uses it
for everybody after that. For a small company it is best to look up its receipts one by one. For the retail customer the
same plan does that, too, for nearly every receipt there is.

<!-- measured: case sniffing -->
|  | Time | Pages read |
| --- | --- | --- |
| everybody who pays at the till, nine receipts out of ten | 21 ms | 6,683 |
| the same, with a plan that was made for a small company | 331 ms | 712,171 |
| the same, with the old plan forced | 20 ms | 6,683 |
| a small company, which gets that plan too | 14 ms | 6,683 |
| everybody, when each customer gets a plan of their own | 22 ms | 6,746 |
| the small company, when each gets a plan of their own | 1.4 ms | 162 |

- perf.ShowRegressedQueries says query 112 took 20.2 ms before and 281.8 ms since then, and has another plan

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

Nobody has changed anything. SQL Server was restarted, or the statistics are new, or memory was short, and this time a
small company came first. What to do, from fast to thorough:

1. **Force the old plan** (`sys.sp_query_store_force_plan`). It works at once, and the program is not touched. Now
   everybody gets the plan for the large customer, and the small ones pay a little for it.
2. **A hint through the Query Store** (`sys.sp_query_store_set_hints`, since 2022). `OPTION (RECOMPILE)` gives each
   customer a plan of their own. The program is not touched either. It costs a few milliseconds of planning each time,
   so it is right for reports and wrong for something that runs a hundred times a second.
3. **Compatibility level 160.** SQL Server 2022 can keep several plans for one query by itself. The lab's databases have
   it. The case goes back to 150 to show the problem, because that is where many databases that came from an older
   server still are.

A forced plan is a loan. It should be on a list with a date, because one day the data will be different.

### Readers wait for writers

Somebody posts a receipt, which takes two seconds, and somebody else asks for the sales of the last hour.

<!-- measured: case readers-wait -->
|  | Time |
| --- | --- |
| readers wait for writers | 1,503 ms |
| readers see what was there before | 37 ms |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

By default SQL Server lets the reader wait until the writer has finished. With `READ_COMMITTED_SNAPSHOT` the reader sees
the row as it was before. The old versions are kept in tempdb, which is why tempdb has a disk of its own here. The lab's
databases have it switched on, and the case switches it off to show the difference.

In an availability group this is already so on a secondary: whoever reads there never waits for the changes that arrive.
That is the other half of the answer. Reports belong on a secondary, and `ApplicationIntent=ReadOnly` at the listener
sends them there.

### Compressed pages

The register of stock movements is the largest table. Its pages compressed:

<!-- measured: case compression -->
|  | Time | Pages read |
| --- | --- | --- |
| reading all of it | 152 ms | 19,253 |
| writing 50,000 rows | 1,509 ms | 1,183,200 |
| reading all of it, compressed | 379 ms | 7,150 |
| writing 50,000 rows, compressed | 2,996 ms | 1,175,461 |

- compressing it took 8.7 s
- with its indexes it needs 132 MB instead of 355

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->

This one has two sides, and that is why it is here. The table needs a good third of the space, on the disk, in memory
and in the time that a restore takes. But when everything is in memory anyway, reading is *slower*, because each page
has to be unpacked, and writing is slower, too.

So the answer depends on where the time goes. If the server waits for the disk (`PAGEIOLATCH`), compression helps. If
the processors are busy, it makes things worse. Months that nobody changes any more are the best candidates: they are
written once and read seldom.

## Maintenance

- **Statistics** every night, but only those that are behind: `maint.UpdateStatistics`. They matter more than
  fragmentation, because every plan depends on them.
- **Indexes** only if their pages are less than 70 % full: `maint.RebuildIndexes`. On an SSD the order of the pages
  hardly matters any more. Empty space matters, because it takes up memory. In an availability group each rebuild is
  also sent to both other servers. That is why it does not run every night for everything.
- **DBCC CHECKDB** once a week on each database, and on every copy that a restore drill makes: `maint.CheckDatabases`.

What changes with a database of a hundred gigabytes and more: [large-databases.md](large-databases.md).

## Settings that matter

Each value stands with its reason in `cfg.InstanceSetting`, and [instance.md](instance.md) explains the important ones.
One query uses one processor on the three servers that people sell on (`max degree of parallelism` = 1). That suits many
short transactions, and it is what the vendor of the 1C platform recommends. On the recovery server, with the few large
queries of the warehouse, it is two.
