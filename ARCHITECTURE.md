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

## When something fails

| What fails | What people notice | What happens by itself | What is left for a person |
|---|---|---|---|
| The primary dies, hangs or is cut off | Nobody can sell for a minute or so. Connections break, and an application has to connect again | The cluster makes another server the primary. The old one comes back as a secondary and takes back what nobody else had received | If it does not come back: [server-down](docs/runbooks/server-down.md) |
| A secondary | Nothing, or some seconds without sales if it dies without a word | The others go on, and the primary keeps the log for it until it is back | If it stays away, the log grows until the disk is full: [replace-a-server](docs/runbooks/replace-a-server.md) |
| Two of the three | Nobody can sell | Nothing, and on purpose: the last one cannot know whether the others are dead or only out of reach | Decide it: [two-servers-gone](docs/runbooks/two-servers-gone.md) |
| All of them, for a power cut | Nobody can sell | The one that knows the most becomes the primary, as soon as the others have said what they know | `make start`, because nothing here starts together with the computer |
| All three, with their disks | Nobody can sell, and the last minutes are gone | Nothing | [all-servers-gone](docs/runbooks/all-servers-gone.md) |
| The backup store | Nothing | Every backup is tried again a minute later. The logs grow meanwhile | After ten minutes somebody is called: [backup-too-old](docs/runbooks/backup-too-old.md) |
| The recovery server | The website shows old states, reports old numbers | The primary keeps the log of `service` until replication has read it | [server-down](docs/runbooks/server-down.md) |
| A load of the warehouse, in the middle | Nothing | What had arrived is in tables that nobody reads. The next load begins where the last whole one ended, and with the price list that was being read | If it fails again: [warehouse-load](docs/runbooks/warehouse-load.md) |
| The program that asks the servers for numbers | Nothing | An alert that says that all others mean nothing now | [monitoring-blind](docs/runbooks/monitoring-blind.md). `uv run opslab status` does not need the monitoring |
| Prometheus, Alertmanager or the mail | Nothing | **Nothing, and nobody is told.** In a company something outside would have to watch them | `uv run opslab verify` finds it, but somebody has to ask |
| `opslab` itself, in the middle of its work | Depends on the work | Nothing goes on alone | Give the same command again. It looks at what is there and does the rest |

## Decisions, and what they cost

| Decision | Why | Price |
|---|---|---|
| Three replicas, and a commit waits for a second one | With two there is no majority when one is gone, and during every update the other would be alone | Memory and disk three times. A commit takes as long as the second disk. With two servers gone nobody can work, although the third one usually has everything |
| The cluster alone decides who the primary is, with Microsoft's agent as it is | One opinion instead of two, and a part that others use as well | About half the time of a failover is waiting that is written into the agent: [where it goes](docs/high-availability.md#where-the-time-of-a-failover-goes). Two of its mistakes are caught from outside, by [scripts in front of the commands that it calls](docs/high-availability.md#what-stands-in-front-of-the-agent), and somebody has to look at them when the agent or Pacemaker gets a new version |
| An ordinary group, not a *contained* one | Replication does not work out of a contained one, and the website lives on it | Logins and jobs are made on every server and can drift apart, so something has to compare them: [logins-differ](docs/runbooks/logins-differ.md) |
| SQL Server writes its backups into the store itself, and a secondary does it | No script in between that can fail without a word, and the primary only serves its users | No differential backups, because a secondary cannot make them. If the store is away there is no backup at all |
| Files in the store are locked, also against the operator | Whoever takes over a server cannot destroy the way back | A mistake stays there, too, and the room is taken until the lock ends |
| Nothing of ours in the 1C database, no index and no trigger | The platform rebuilds its tables and would throw it away: [whose job is what](docs/1c.md#whose-job-is-what) | A missing index is found here, and somebody else has to add it |
| Servers are containers with systemd, and Ansible installs SQL Server on them | An update, a dead service and a server that comes back are what they are on a real machine, and can be tried a hundred times | No fencing, and Integration Services in a container is something that Microsoft does not support |
| SQL Server 2022 on Ubuntu 22.04 | It is the newest pair for which there are Integration Services for Linux | Both have successors, and the lab says nothing about them |
| Packages, dashboards and the tables with measured numbers are generated | They can be compared with yesterday's, and a test fails if somebody has changed one by hand | A package is written in Python and not drawn. Visual Studio has never opened one |
| One command at a time may change the lab | Two repairs at once are worse than none | The second one is refused and has to be given again |

**Left out on purpose:** differential backups for databases of this size, a failover cluster instance (it needs a disk
that two servers share), and everything that does not exist on Linux: mirroring, merge replication, the catalog of
Integration Services. The [other ways](docs/high-availability.md#the-other-ways-and-where-they-are) and the [differences
on Windows](docs/instance.md#the-same-on-windows) have pages of their own.

## Folders

| Folder | What is in it | Runs |
|---|---|---|
| `infra/` | The servers' image, the locked list of packages, Ansible's roles | by `opslab servers` |
| `db/` | One folder for each database: `migrations/` once and in order, `programmable/` whenever a file has changed (Flyway). `db/instance/` is what belongs to a server and not to a database | by `opslab up`, `servers`, `load` |
| `src/opslab/` | The program: builds, breaks, repairs and measures | here |
| `ssis/` | Packages of Integration Services, written by `opslab ssis` | on `sql4` |
| `monitoring/` | Rules for alerts, queries for numbers, dashboards written by `opslab dashboards` | in containers |
| `docs/` | Runbooks, postmortems, explanations | |
| `measurements/` | What drills and cases measured. The tables in `docs/` are made from it by `opslab numbers` | |
| `secrets/` | Passwords, keys, certificates. Made here once, never in git | |

**Where does logic belong?** Into T-SQL if a server has to do it alone at night: backups, maintenance, checks. Into
Python if several machines are involved or somebody starts it. Into Ansible if it is about what a server *is*.
Integration Services only move rows, and T-SQL decides what they mean.

## The program

A module may use its own layer and those above it in this table. `tests/unit/test_architecture.py` reads this table and
fails if the code does something else.

| Layer | Modules |
|---|---|
| Ground: no server is asked | `errors`, `console`, `lab`, `turn`, `vault`, `packages`, `dtsx` |
| One thing outside each | `shell`, `sql`, `room`, `servers`, `install`, `store`, `catalog`, `group`, `cluster`, `databases`, `clocks`, `monitoring` |
| One job each | `onec`, `history`, `cashiers`, `backups`, `replication`, `warehouse`, `ssis`, `dashboards`, `status`, `promises`, `pruning`, `patch`, `rebuild`, `lifecycle`, `explain`, `up` |
| Breaking and measuring | `story`, `drills`, `cases`, `big`, `measurements` |
| The command line | `cli` |

`lab` is the only module that knows names, addresses and folders. `console` is the only one that prints. An error that a
person is meant to read is a `LabError`, and everything else is a bug.

## If this changes, where?

| Change | Where |
|---|---|
| One more job for every server | A procedure in `db/dba/programmable/`, a row in `ops.Job` by a new migration |
| Another value for a setting | A row in `cfg.InstanceSetting` or `cfg.DatabaseSetting`, by a new migration |
| One more database in the group | `lab.GROUP_DATABASES`, `db/create/`, a folder in `db/`, a row in `bak.Policy` |
| Another build of SQL Server | `infra/packages.json` |
| More memory for a server | `compose.yaml`. A server that exists stays as it is: `opslab replace …` makes a new one |
| Another image for the servers | `infra/server/`, then `docker compose build sql1`, and `opslab replace …` for each |
| One more alert | A rule, a case in `tests/alerts/`, a page in `docs/runbooks/`. A test fails until all three are there |
| One more drill | A function in `drills/outages.py` or `drills/data.py`, a line in `drills/__init__.py` |
| Another address range | `LAB_NET` in `.env` |

## Threats

What is worth protecting: that people can sell, the confirmed sales, and the customers' names. What was thought of, and
what stands against it:

| Who | What they could do | What stands against it |
|---|---|---|
| Somebody with the password of the trade system | Everything in `trade`, because the platform has to own it | Nothing in any other database. The delayed copy and the backups cannot be reached from there. The audit writes down who dropped or changed a table |
| Somebody who has taken over a server | Read its databases and the backups, because the server has the key and the certificate for them. **From one replica they get everywhere.** Each member of the cluster decides what the others run as root, which was tried here, and replication signs in at `sql4` as an administrator with a password that every replica has | Cannot destroy the backups: the servers' key may not delete, the files are locked, and the parts of the store that ask for no key can be reached only by the store itself. So there is something to begin again from. The way from `sql4` to the replicas is narrower. It has no administrator's password for them, but the login that reads the log for replication may change everything in `service` |
| Somebody who listens on the network | | TLS for every client, with a certificate that is checked. The group's own traffic and the cluster's heartbeat are encrypted. Not checked: the connection of Integration Services, see [docs/replication-and-warehouse.md](docs/replication-and-warehouse.md). Not encrypted: the monitoring's own pages. Whoever reaches those can also silence an alert |
| A supplier's file with something nasty in it | Break the load, or bring wrong prices in | The name is checked before it gets onto a command line, columns have types, and a file with too much nonsense is refused as a whole. The login of the load can read five tables of `trade` and change nothing there |
| A package or an image that is not what it was | Run in every server | Checksums for packages, digests for images, hashes for Python, commits for the pipeline's actions. The servers' own image is built here, and nobody is asked for it by name |
| The administrator, tired, at night | Delete the wrong thing | Commands that delete ask first. What costs confirmed work wants `--accept-loss`. A wrong UPDATE can be taken back for two weeks |

**Accepted.** `secrets/` lies on this computer, readable for its owner only. Whoever is that user has everything. The
backups are encrypted, the database files on the servers' disks are not. Containers are not virtual machines: they share
the computer's kernel, and those of the servers may set up their own network and firewall. All of this is a lab. In
production the secrets would be in a vault, the servers on different machines, and the backups in another building.
