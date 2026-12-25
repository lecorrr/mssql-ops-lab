# Settings are not as they should be

Alert: `SettingsChanged`

The toolbox knows how every instance and every database should be set, and why. Somebody has changed something by hand,
or a new database has come without its settings.

## First

```bash
uv run opslab sql sql1 "SELECT * FROM cfg.Drift"
```

Who was it, and when?

```bash
uv run opslab sql sql1 "EXEC sec.ShowChanges"
```

One line for each change, with how often it was made, and the newest first. `Program` tells people and machines apart:
`monitor-ag_cluster-…` is the cluster, and `opslab`, `SQLCMD` and `Microsoft JDBC Driver …` are commands of this
repository.

## Then

- **The change was a mistake:** put everything back as it should be.

```bash
uv run opslab sql sql1 "EXEC cfg.Apply"
```

- **The change was right:** then it belongs into the repository, in `db/dba/migrations`, with its reason. Otherwise the
  next `cfg.Apply` takes it back, and a new server never gets it.

What stays in the table after `cfg.Apply` cannot be changed while people work. That is `tempdb`: its files only move
when SQL Server starts. For the servers of the group that means one after the other: `uv run opslab patch --to same`.
