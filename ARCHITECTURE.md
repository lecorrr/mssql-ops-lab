# Architecture

What the lab may never do, what it consists of, what happens when a part of it fails, and where a change belongs. How
each part works is in [docs/](docs/).

## What it may never do

1. **Lose a sale that was confirmed**, because one server has died.
2. **Sell in two places at once.** Two servers that both believe to be the primary are two truths, and nobody can put
   them together again.
3. **Lose the backups together with the databases**, whether by a mistake, a fire or somebody who has taken over a
   server.
4. **Say that all is well when it does not know.** A part that does not answer is a fault, and never a green light.
5. **Bring down the computer that it runs on.** That one has other work to do.

Every decision below serves one of these. How long nobody can sell and how much may be lost has a number, and the way to
check it, in [docs/high-availability.md](docs/high-availability.md).

## Machines

```
   this computer: uv run opslab …, Ansible, a browser
        │                                       network 10.77.0.0/24, with no way out
  ══════╪════════════════════════════════════════════════════════════════════════
        │      trade-ag .20 (listener: whoever is the primary)
        │            │
     sql1 .11 ══ sql2 .12 ══ sql3 .13            Pacemaker, availability group trade_ag:
        │            │            │              trade, service
        │            │ log backups, full backups, encrypted
        │            ▼
        │         s3 .30 ─────────────┐          the backup store
        │                             ▼
        └──── replication ──────► sql4 .14       recovery server: delayed copies, restore drills,
              sales, by SSIS                     dwh (warehouse), web (the website's copy), distribution
                                      │
     sql-exporter .43 ─► prometheus .41 ─► alertmanager .42 ─► mailpit .44
                              └─► grafana .40
```

The four servers are containers with systemd in them. SQL Server is not in the image: Ansible installs it from packages,
the way it would on a real machine, and that is also how it is updated. Each container has a hard memory limit, nothing
starts with the computer, and no port is published.

## Databases

| Database | Where | What |
|---|---|---|
| `trade` | the group | The trade system, tables as 1C:Enterprise makes them: [docs/1c.md](docs/1c.md) |
| `service` | the group | Repair orders of the service centre. Procedures, functions and triggers, because nobody else's platform owns it |
| `dba` | every server, each its own | The administrator's tools: settings, jobs, backups, maintenance, performance, audit, views for the monitoring |
| `dwh` | `sql4` | The warehouse: sales by day, shop and item |
| `web` | `sql4` | What the website may know: the number and the state of a repair order |

The group's databases know nothing of `dba`, and `dba` reads them only through their names. So `dba` can be put on any
SQL Server without changing its databases.
