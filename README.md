# mssql-ops-lab

[![CI](https://github.com/lecorrr/mssql-ops-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/lecorrr/mssql-ops-lab/actions/workflows/ci.yml)

SQL Server for a company whose tills may not stop: three servers in an availability group, a fourth for reports and
restores, backups that nobody can delete early, monitoring with a page for every alert, and thirteen drills that break
or change something while people work. It all runs on one computer, and one command removes it again.

[Українською](README.uk.md)

The company is made up: a chain of 60 tool shops with one warehouse and a service centre. Its trade system is a
1C:Enterprise database, with the tables, names and habits of a real one, but **there is no 1C server here**. This is a
lab and not a story about production. Every time in it was measured on it, and what could not be tried says so.

## What happens when it breaks

Cashiers sell twenty times a second while something is broken on purpose. Afterwards every sale that was confirmed to
them is looked up in the database. `make drill NAME=power-cut` does it again on your computer.

<!-- measured: drills -->
| Drill | What happens | Nobody could sell | Confirmed sales lost |
| --- | --- | --- | --- |
| `planned-move` | Move the primary to another server while people work | 24 s (24 s to 25 s in 5 runs) | 0 of 3,231 |
| `power-cut` | Pull the plug of the server that is the primary | 42 s (42 s to 47 s in 5 runs) | 0 of 7,478 |
| `hung-server` | SQL Server on the primary hangs: the process is there, and answers nobody | 71 s (66 s to 80 s in 5 runs) | 0 of 2,942 |
| `cut-off` | The primary loses the network to the other two, but not to everybody | 46 s (44 s to 48 s in 5 runs) | 0 of 4,129 |
| `two-down` | Two of the three servers lose their power, and the last one may not decide anything alone | 62 s | 0 of 4,825 |
| `blackout` | All servers and the store lose their power at the same moment, and get it back | 70 s (68 s to 72 s in 3 runs) | 0 of 1,676 |
| `group-dropped` | Somebody drops the availability group on the primary, and the cluster finds nobody who may take over | 39 s (35 s to 52 s in 3 runs) | 0 of 7,587 |
| `all-lost` | The room with the three servers burns down. What is left is the store, the recovery server and this repository | 235 s | 413 of 1,355 |
| `new-server` | A secondary is lost with its disk, and a new server takes its place while people work | 12 s | 0 of 3,303 |
| `recovery-lost` | The recovery server is lost with the delayed copies, the warehouse and the website's database | not at all | 0 of 6,320 |
| `rolling-update` | Another build of SQL Server on all four servers during working hours, and the way back to the first one | 63 s | 0 of 12,692 |
| `bad-update` | Somebody means one price and changes them all, because the WHERE is missing | not at all | 0 of 341 |
| `damaged-page` | A disk returns something else than what was written to it | not at all | 0 of 564 |

- `planned-move`, `hung-server`, `cut-off`, `two-down`, `group-dropped`, `all-lost`, `new-server`, `recovery-lost`, `rolling-update`, `bad-update`, `damaged-page`: Measured on 2026-12-24 with 4 threads, 16 GiB of memory.
- `power-cut`, `blackout`: Measured on 2026-12-25 with 4 threads, 16 GiB of memory.
<!-- end -->

Each of them has a page in [docs/runbooks/](docs/runbooks/README.md), and so has each alert. What went wrong while this
was built is in twenty-eight short [postmortems](docs/postmortems/README.md).

## What is in it

**High availability.** An availability group on three servers, held together by Pacemaker, with a listener that moves
along. A commit waits for a second server. If nobody can tell who has the data, nobody sells: a server that is cut off
refuses to work. [How it works, where the seconds go, and how to get here from mirroring](docs/high-availability.md).

**Backups.** Log backups every five minutes and full ones every night, made on a secondary, encrypted, in an S3 store
that keeps them locked. A copy that stays half an hour behind, for the UPDATE without a WHERE. Every week a restore to a
moment that is chosen at random and has to prove that it is that moment. [Backups](docs/backups.md).

**Performance.** Waits and file times of every minute, the Query Store, blocking and deadlocks with both sides. Five
slow things with their repair, measured before and after. [Performance](docs/performance.md).

**Monitoring.** Prometheus, Alertmanager and Grafana. 32 alerts, each with a test, and each with a page that begins with
the first step. [Monitoring](docs/monitoring.md).

**Replication and a warehouse.** The website gets the state of repair orders by transactional replication, which
survives a failover. Three packages of Integration Services load the sales into a columnstore. [Replication, Integration
Services and the warehouse](docs/replication-and-warehouse.md).

**1C.** What `_Document40` and `_Fld43` are, whose job an index is, and a check that finds registers whose totals are
wrong. [A 1C database, seen from SQL Server](docs/1c.md).

**Servers from nothing.** Ansible installs SQL Server from packages onto empty servers. Every setting has its reason in
a table, and an alert if somebody changes it by hand. [An instance](docs/instance.md). A new build goes onto one server
after the other while people work, and can go back. [Updates](docs/runbooks/update-sql-server.md).

**What changes with size.** The same tasks on a larger database, done the usual way and then the way for a large one.
[Large databases](docs/large-databases.md).

## Run it

You need Linux on x86-64, Docker Engine 28 or newer with the Compose plugin, make and [uv](https://docs.astral.sh/uv/).
Together the containers can take 12.3 GiB of memory and no more. On the disk the lab takes 25 GB at the start, and with
its backups and logs it grows, so it asks for 30. Both are checked before anything starts.

```bash
make up
```

The first time this downloads 2.5 GB. All in all that took 6 minutes on a desktop with 24 threads, and 12 on a machine
with 4. If something interrupts it, the same command goes on where it was.

```bash
make verify
```

```bash
make sell MINUTES=30
```

Then look at it, and break something:

| Where | What |
|---|---|
| <http://10.77.0.40:3000> | Grafana, without a login |
| <http://10.77.0.44:8025> | The mails that the alerts send |
| `make status` | One look at everything, for whoever has just been called |
| `make drill` | The list of drills |
| `uv run opslab sql trade-ag` | sqlcmd on whichever server is the primary |

`make` alone lists every command. SQL Server runs as the free Developer edition, which is not for production, and
building the lab accepts Microsoft's licence terms for it.

## It takes memory, and gives it back

Every container has a hard limit, and `make up` refuses to start if the computer itself would keep less than 2 GiB. Then
it says what uses the most. A Compose project or a unit of Podman is one line there, because that is what one stops.
Nothing starts together with the computer, and no port is open to the network.

| | |
|---|---|
| `make stop` | Stops everything. The memory is free again, the databases stay |
| `make start` | Goes on where it was, also after a power cut |
| `make purge` | Deletes everything: containers, databases, backups, images, packages and passwords. It says how much is free again, and how to delete what Docker and uv keep for all projects together |

## Checks

`make check` needs no servers: ruff, strict mypy, sqlfluff, ansible-lint, unit tests, and every alert rule against
made-up numbers. It fails if a page names a command, a test, a file or an alert that does not exist, or shows a number
that is not the measured one. At the end it changes the program itself in more than a thousand small ways, and the tests
have to notice at least 85 % of them. `make test-lab` asks the running lab. The pipeline does both on a lab that it
builds from nothing, breaks it, and removes it. GitHub's runners for private repositories have too little memory for the
lab, so there it only does the first part.

## Layout

```
infra/         the servers: an image without SQL Server, and Ansible, which installs it
db/            a folder for each database, migrations and procedures
src/opslab/    the program: builds, breaks, repairs, measures
ssis/          packages of Integration Services
monitoring/    alert rules, queries, dashboards
docs/          runbooks, postmortems, explanations
measurements/  what the drills measured; the tables in docs/ are made from it
```

[ARCHITECTURE.md](ARCHITECTURE.md) has the machines, who may use what, and what was thought of in the way of attacks.

## What it is not

- **Not Windows.** SQL Server is the same, but clusters, services and the setup are not. [What is different
  there](docs/instance.md#the-same-on-windows) comes from Microsoft's documentation and was not tried.
- **Not five machines.** The servers are containers on one computer, so one power cut takes all of them. That happened
  more than once while this was built. Nothing was lost, but it showed [a cluster that was too
  impatient](docs/postmortems/19-the-impatient-cluster.md) and [a copy that was left
  behind](docs/postmortems/22-the-copy-that-was-left-behind.md). Now there is a drill for it.
- **No fencing.** In production Pacemaker has to be able to switch a server off. Containers cannot do that to each
  other. [What that means](docs/high-availability.md#what-is-missing-here-fencing).
- **Not a way to run it.** Here a container stands for a server, so that a computer at home can have four of them.
  Microsoft does not support Integration Services in a container.
- **Nothing here was a terabyte.** [Large databases](docs/large-databases.md) says how large the largest one was.

## If it does not start

- **`uv run` stops with an error about a pytest or ROS package.** Another program has set `PYTHONPATH` for the whole
  shell. The Makefile takes it away. Before `uv run` by hand: `unset PYTHONPATH`.
- **"… is already in use here".** The lab's network is 10.77.0.0/24. A line `LAB_NET=10.78.0` in a file `.env` moves it.
- **"bind source path does not exist: …/packages".** `docker compose up` alone does not start the lab. `make up` does,
  because the servers need packages, keys and an installation first.
- **"This Docker keeps its networks in a virtual machine…".** Docker Desktop and rootless Docker cannot be used, because
  the servers are reached by their own addresses.

## License

MIT. SQL Server is a trademark of Microsoft, and 1C:Enterprise one of 1C. This project has no connection with either.
