# Update SQL Server

One server after the other, while people work. Nobody can sell for half a minute, once, when the primary moves.

## First

- Read the notes of the update, especially what it says about availability groups and known issues.
- All three replicas have everything, and the backups are fresh: `uv run opslab verify`
- Do it when a half minute without sales hurts least.

## Then

`infra/packages.json` names the builds with their addresses and checksums. A new one is added there first.

```bash
uv run opslab patch --to update
```

What it does, in this order:

1. A full backup of the databases of the group.
2. `sql4`, which nobody sells on.
3. The two secondaries, one after the other. Each is suspended first (`SET HADR SUSPEND`), so that the primary does not
   wait for it any more, and then the cluster takes its hands off it (`pcs node standby`). The next one has to wait
   until this one has everything again and the cluster has taken it back, which can be ten seconds later.
4. The primary moves to a server that is done.
5. The old primary, as the last one.

**Why suspend it?** A primary waits for every secondary that is synchronized. If one just goes away, the primary notices
after ten seconds of silence, and nobody can commit anything until then. [How that was
found](../postmortems/02-ten-seconds-for-a-secondary.md).

**The order matters.** A newer secondary understands the log of an older primary, but not the other way round. If the
primary were updated first, no other replica could follow it.

## The way back

Within SQL Server 2022 every build can be exchanged for an older one, in the same order:

```bash
uv run opslab patch --to installed
```

There is no way back to an older major version, except a restore on another server.

## If it stops in the middle

Two builds side by side are allowed for as long as it takes. The server that it was working on is still suspended then:
nobody waits for it, and it gets nothing new, so there is one copy less. Repair that server, and run the same command
again. It resumes it and goes on with those that are not done.

If SQL Server does not start with the new build, its error log says why:

```bash
uv run opslab shell sql2 "tail -50 /var/opt/mssql/log/errorlog"
```

The last way out is a new server in its place: [replace-a-server](replace-a-server.md).

Drill: `uv run opslab drill rolling-update`, there and back.
