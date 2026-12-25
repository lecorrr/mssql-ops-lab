# A server does not answer

Alerts: `ServerDown`, `ClusterMemberMissing`

One of the four servers takes no connections. If it was the primary, another one is the primary by now: the cluster
needs less than a minute for that. With two replicas left every commit still has a second copy. With one more loss
nobody could work, so this is urgent even if nobody has noticed.

## First

```bash
uv run opslab status
```

Is there a primary, and do the other replicas say "synchronized"? Then people are working and there is time. If not:
[no-primary](no-primary.md).

## Then

Is the machine on?

```bash
docker compose ps --all sql2
```

If it is off, start it. In real life this is the hypervisor, the power or somebody's foot.

```bash
uv run opslab start
```

If it is on, ask its services, and then its log:

```bash
uv run opslab shell sql2 "systemctl status mssql-server pacemaker corosync --no-pager"
```

```bash
uv run opslab shell sql2 "tail -60 /var/opt/mssql/log/errorlog"
```

`Unit mssql-server.service could not be found` means that this is not the old server any more, but an empty one with its
name. That happens when somebody uses `docker compose up` after `compose.yaml` or the image has changed: what had been
installed was in the old container. Put a whole one in its place: [replace-a-server](replace-a-server.md).

If its own log ends in the middle of a normal day, the service knows how SQL Server ended:

```bash
uv run opslab shell sql2 "journalctl --unit mssql-server --grep 'process exited' --no-pager"
```

`status=137` and `status=9/KILL` mean that it was killed. If nobody did that, it was the kernel, because the memory was
used up. The kernel writes down whom it killed and how much memory that one had. The servers here are containers, so
that is the log of this computer. On a real server it would be the server's own:

```bash
journalctl --dmesg --grep 'Killed process' --no-pager
```

SQL Server is started again by itself. If it happens twice, its limit is too high for the machine, or something else on
the machine needs more than it should.

## When it is back

It joins the others by itself and catches up. That takes seconds after a short absence. A server that was the primary
when it died first has to take back what nobody else had received, and that can take a few minutes. It never becomes the
primary again just because it is back.

If it will not come back today, build a new one: [replace-a-server](replace-a-server.md).

`sql4` is not in the cluster. Without it people can sell, but there is no fresh list of the backups, no delayed copy, no
warehouse, and the website shows old states.

Drill: `uv run opslab drill power-cut`
