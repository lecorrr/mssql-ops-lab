# There is no primary

Alerts: `NoPrimary`, `GroupSilent`, `ClusterWithoutMajority`

Nobody can sell. The cluster makes a server the primary only if two of the three can talk to each other, because
otherwise two halves could each choose their own.

## First

```bash
uv run opslab status
```

How many of `sql1`, `sql2` and `sql3` answer?

| Answer | What to do |
|---|---|
| all three, or two | The cluster should have decided within a minute. Ask it why not, see below |
| one | [two-servers-gone](two-servers-gone.md) |
| none | Start them: `uv run opslab start`. After a power cut of all three they come back by themselves, and people can work within three minutes. The first of them can pass without a sign of life, because SQL Server reads 1.3 GB before it answers. If their disks are gone: [all-servers-gone](all-servers-gone.md) |

## Ask the cluster

On any server that answers:

```bash
uv run opslab shell sql1 "pcs status --full"
```

- **maintenance-mode is on:** the cluster was told to do nothing. [primary-pinned](primary-pinned.md)
- **"partition WITHOUT quorum":** this server does not see the others. If the others see each other they have a primary,
  and only this server's network is the problem.
- **Failed Resource Actions:** the reason is behind it in quotes. When it is repaired, let the cluster try again:

```bash
uv run opslab shell sql1 "pcs resource cleanup ag_cluster-clone"
```

- **One server says "not running" or "Did not find AG row", and the others "not synchronized" or "Not enough
  replicas":** somebody has dropped the group on the first one. See below.
- **One server says "not synchronized", another one "Not enough replicas", and the third is gone:** the two that are
  left take turns, and that does not end by itself. [See below](#two-servers-take-turns).
- **One server is "Stopped" and has a fail count:** its health check has failed, and the cluster leaves it alone for a
  minute. If that is true of all three, wait for that minute, or use the command above.
- **Nothing of this:** the cluster's own log says what it has ordered, what came of it, and why it does not go on. Lines
  from the agent that asks SQL Server begin with `ag(ag_cluster)`. Without the filter there are hundreds a minute, and
  all is well in them.

```bash
uv run opslab shell sql1 "grep -E '(error|warning|notice): |ERROR' /var/log/pacemaker/pacemaker.log | tail -40"
```

## There is a primary, and still nobody can sell

It confirms a sale only when a second server has it too, and the alert counts that as well: for more than 90 of the last
300 seconds nobody could confirm anything.

- **The primary comes and goes, and `opslab status` says "pinned by cli-prefer-…":** the cluster has an order to use a
  server that cannot take over. It stops the primary, fails, and begins again. Take the order back. People can work
  again within a minute:

```bash
uv run opslab shell sql1 "pcs resource clear ag_cluster-clone"
```

- **The two others are "suspended" or "not synchronizing":** [replica-not-synchronized](replica-not-synchronized.md). As
  soon as one of them has everything, people can work.

## Two servers take turns

One of them has everything and the other one is behind. While one has its turn, the other one is barred because it has
just failed. Which one has everything? The primary that is gone counts as complete, too, but it is not there:

```bash
uv run opslab sql sql1 "SELECT R.replica_server_name AS server, MIN(CONVERT(int, D.is_failover_ready)) AS complete FROM sys.dm_hadr_database_replica_cluster_states AS D INNER JOIN sys.availability_replicas AS R ON R.replica_id = D.replica_id GROUP BY R.replica_server_name"
```

Tell the cluster to take that one, and lift both bars at the same moment. Here it is `sql1`:

```bash
uv run opslab shell sql1 "pcs resource move ag_cluster-clone sql1 --master && pcs resource cleanup ag_cluster-clone"
```

It is the primary after about half a minute. Then take the order back, or it pulls the primary to that server again
after the next failover:

```bash
uv run opslab shell sql1 "pcs resource clear ag_cluster-clone"
```

## Somebody has dropped the group

On a secondary people do not notice it: [replica-not-synchronized](replica-not-synchronized.md). On the primary the
cluster cannot help. While the group goes, SQL Server marks the copies on the others as not synchronized, and then
nobody may take over.

Ask all three servers. On which one are `service` and `trade` ONLINE and in no group?

```bash
uv run opslab sql sql1 "SELECT name, state_desc AS state, IIF(group_database_id IS NULL, 'no', 'yes') AS in_the_group FROM sys.databases"
```

That one has everything that was ever confirmed, and what people did in the seconds after the group was dropped is
**only** there. Build the group again around it. People can work after some seconds, and then the others get new copies:

```bash
uv run opslab recover three sql1
```

It refuses if the databases are not open there, or if people can work on another server as well.

## Do not

Do not make a server the primary with `ALTER AVAILABILITY GROUP … FAILOVER`. The cluster would undo it. And
`FORCE_FAILOVER_ALLOW_DATA_LOSS` does not help either: it was tried here with two servers gone, and the databases never
opened. What works is in [two-servers-gone](two-servers-gone.md).

## If `ClusterWithoutMajority` names one server and the others work

That server is cut off. If it was the primary it refuses writes, because it gets no confirmation from a second server,
and the others have a new primary within a minute. Repair its network. It then comes back by itself.

Drills: `uv run opslab drill cut-off`, `uv run opslab drill group-dropped`

<!-- measured: drill group-dropped -->
| After | What happened |
| --- | --- |
| 0.0 s | the availability group is dropped on sql1, the primary |
| 32.3 s | nobody took over. sql1 has everything, and nobody gets there |
| 157.0 s | all three replicas have everything again |
| 166.3 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-24 with 4 threads, 16 GiB of memory. The middle one of 3 runs.
<!-- end -->
