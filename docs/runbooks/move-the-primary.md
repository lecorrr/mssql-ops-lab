# Move the primary

For planned work on the server that is the primary. People can still work, but for less than a minute nobody can confirm
a sale.

## First

All three replicas have to have everything:

```bash
uv run opslab status
```

## Then

To any server that has everything, or to the one that you name. The command refuses if that one lacks something:

```bash
uv run opslab move sql2
```

It writes all changed pages of the old primary to its disk first. That makes the return of that server much faster:
without it, almost four times as much time passed until all three had everything again.

By hand it is the cluster that has to be asked, never SQL Server. `ALTER AVAILABILITY GROUP … FAILOVER` would be undone
by the cluster. And the cluster does not look whether the server has everything: it stops the primary, and only then
does SQL Server refuse. So look at `opslab status` once more. First wait until the cluster has nothing else to do. If a
server has only just come back, people would otherwise wait for that too:

```bash
uv run opslab shell sql2 "crm_resource --wait"
```

```bash
uv run opslab shell sql2 "pcs resource move ag_cluster-clone sql2 --master"
```

The last command is as important as the one before it, see [primary-pinned](primary-pinned.md):

```bash
uv run opslab shell sql2 "pcs resource clear ag_cluster-clone"
```

Drill: `uv run opslab drill planned-move`
