# High availability

Three servers have the databases that people sell with. If one of them dies, another goes on by itself, and nothing that
was confirmed to a cashier is lost.

| Promise | Value | How it is checked |
|---|---|---|
| Work that may be lost when one server dies | none | Cashiers remember every confirmed sale, and after a drill all of them are looked up in the database |
| Time without sales when one server dies | up to 60 seconds | The same cashiers, every pause of more than a second is measured |
| The same when it does not die but hangs | up to 90 seconds | The drill `hung-server`. See [below](#a-server-that-is-not-dead) |
| Two servers die at the same time | A person decides, and the last one goes on within a minute after that | [two-servers-gone](runbooks/two-servers-gone.md) |
| Work that may be lost when all three burn down | up to five minutes | A log backup every five minutes, and [all-servers-gone](runbooks/all-servers-gone.md) |

## What has been tried

Each line is a drill that breaks something on purpose while cashiers make about twenty sales a second. It fails if a
confirmed sale is missing, or if there are more pauses than there should be.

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

`uv run opslab drill` lists them and `uv run opslab drill power-cut` runs one. How long a failover takes depends on the
moment in which it hits, so `--times 5` repeats it: the table shows the middle run, and the shortest and the longest.
The times of each step are in `measurements/drills`.

A lab on one computer measures the order of things and what they cost. The network between these servers is faster than
any real one, and five servers share one disk. Measure again where it matters.

## How it is built

```
  cashiers ──► trade-ag (one address, always at the primary)
                  │
        ┌─────────┼─────────┐
        ▼         ▼         ▼
      sql1 ◄──► sql2 ◄──► sql3        each has all the data, on its own disk
        └── Pacemaker, corosync ──┘   two of three have to agree on who is the primary
```

- **A commit waits for a second server.** The primary writes the transaction to its own log, sends it to both others,
  and answers "committed" when the others have it on disk, too. If one of them is away it goes on with the other:
  `REQUIRED_SYNCHRONIZED_SECONDARIES_TO_COMMIT = 1`. If both are away, nobody can commit. That is on purpose. A sale
  that only one server knows is a sale that can be lost.
- **The cluster decides, not SQL Server.** On Linux that is Pacemaker (`CLUSTER_TYPE = EXTERNAL`), on Windows it would
  be Windows Server Failover Clustering. A server that does not see at least one other stops being the primary.
- **Applications know one name.** The address moves to the new primary. Whoever says `ApplicationIntent=ReadOnly` is
  sent to one of the other two, and that is where reports belong.
- **Three replicas and not two.** With two there is no majority when one is gone, and during every update the other
  would be alone. With three, one can be updated while the other two still have everything twice.

## Where the time of a failover goes

When a server loses its power, on this computer:

| Seconds | What happens |
|---|---|
| about 8 | The other two notice that nobody answers, and agree that this server is gone |
| up to 6 | A health check that has just begun on one of them has to end first |
| about 10 | Microsoft's resource agent asks both at the same time how up to date they are. It waits five seconds twice, in its own code |
| about 6 | SQL Server gets the role. The agent then asks for its health, and that answer takes five seconds |
| under 1 | The address moves |
| 5 to 16 | After every promotion the agent takes the other secondary offline, and the next health check there brings it back. Until then a commit has nobody who confirms it (error 988) |

It was more, and it was a matter of luck: [the checks that were in the way](postmortems/13-the-checks-in-the-way.md) and
[the cluster that took its time](postmortems/15-the-cluster-that-took-its-time.md). What is left is mostly in the code
of Microsoft's agent. The first line can be cut to about four seconds, and then a network that hiccups for three seconds
causes a failover. An application that has to be faster than this needs a queue in front of the database, not another
setting.

## What the applications have to do

- **Connect to the listener**, never to a server.
- **Try again.** Every connection breaks in a failover. A program that shows an error message and gives up turns a
  minute into a morning.
- **Know what they have asked for already.** The connection can break after the `COMMIT` and before the answer. Then
  nobody knows whether the sale exists. The lab's cashiers give each receipt its identity *before* they send it, and ask
  again with the same one. The database says "I have that". In the table above this is a sale that was not lost, only
  its confirmation was.
- **Not expect a report to be of this second.** A secondary has the log at once and applies it a moment later.

## A server that is not dead

A dead server is the easy case. These three are harder.

**Cut off.** The primary loses the others and still answers everybody who reaches it. If it went on selling there would
be two truths. It cannot: no other server confirms its commits. Within seconds its own cluster also notices that it is
alone, and takes the role away from it. The drill `cut-off` tries to write there and has to be refused.

**Hung.** The process is there and does not answer. The cluster asks the primary for its health every ten seconds and
waits 30 seconds for the answer. Then it asks it to give up the role, waits ten more, kills it, and makes another one
the primary. That takes longer than a power cut, because a server that is only very busy must not be killed. The one
that hung is left alone for a minute (`migration-threshold=1`) and comes back as a secondary. It would be a bad choice
for a primary.

**Without its group.** Somebody types `DROP AVAILABILITY GROUP` on the primary. All databases stay open there, and until
the cluster's next check people go on selling, on one server alone. Then the address is gone. Nobody else may take over,
because SQL Server marks the other copies as not synchronized while the group goes, and that is right: they lack the
last seconds. The cluster asks one after the other, in vain. This needs a person, and
[no-primary](runbooks/no-primary.md) says what they have to do. The drill is called `group-dropped`.

## When all of them were off

A power cut takes all servers at once and gives them back at once. Then nobody is left who could say how things were.
Three things have to be right:

- **SQL Server first, the cluster after it.** Otherwise the cluster asks a server that is only starting, takes it for
  one that hangs, and kills it: [the impatient cluster](postmortems/19-the-impatient-cluster.md).
- **No open databases without a primary.** A secondary that finds none closes the group's databases until the cluster
  has chosen one. Otherwise they all ask the old primary, which is there and does not answer, and one of them may miss
  that there is a new one: [the copy that was left behind](postmortems/22-the-copy-that-was-left-behind.md).
- **Nobody decides alone.** No server can know by itself whether it has the latest sales. The cluster waits until all
  three have said how far they are, and takes one that has everything.

The drill `blackout` takes the power away from all four servers and the store while cashiers sell:

<!-- measured: drill blackout -->
| After | What happened |
| --- | --- |
| 0.0 s | nothing has power any more |
| 38.6 s | the power is back, and SQL Server answers everywhere |
| 62.1 s | sql3 is the primary |
| 80.9 s | all three replicas have everything again |
| 127.9 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-25 with 4 threads, 16 GiB of memory. The middle one of 3 runs.
<!-- end -->

The computer itself stays on in this drill, so what was on its way to the disk still gets there. That a commit is not
confirmed before it is really on the disk is a promise of SQL Server and of the disk, and this does not test it.

## What stands in front of the agent

The agent that connects SQL Server with the cluster is Microsoft's, just as the package brings it. Two of its mistakes
can cost an outage, and both are in what it asks the cluster and what it tells it. For that it calls two commands, and
`/usr/local/sbin` comes first in its PATH. So two small scripts stand there in front of them:

| Command | What goes wrong without the script | What the script does |
|---|---|---|
| `crm_resource --locate`: who is the primary? | For a second after a dead primary has come back there are two names, and the agent takes the new primary offline: [two primaries for a second](postmortems/26-two-primaries-for-a-second.md) | Asks again until there is one name, for up to ten seconds |
| `crm_master`: how good would this server be as the primary? | A server that is behind gets as many points as one that has everything. If only these two are left there may never be a primary again: [the wrong one first](postmortems/27-the-wrong-one-first.md) | Gives five points instead of ten to one that is behind |

Everything else goes through as it is. `make test-lab` finds out whether a new version of the agent or of Pacemaker
still asks in this way.

## What is missing here: fencing

A cluster for real data needs a way to switch off a server that does not answer: through its power supply, its
hypervisor, or a watchdog. Pacemaker calls it STONITH, and does not start resources without it unless it is told to.
Containers have no plug that could be pulled, so here it is off (`stonith-enabled=false`).

What protects the data in its place is the rule about the commit: a server that is alone cannot confirm anything. What
is **not** protected is a program that reads from the old primary and believes it, or two servers with the same address
for a few seconds. In production this setting would be a reason not to go live.

Fencing also tidies up. A cluster that has switched a server off forgets what ran there. Without that a primary that
comes back from the dead counts as one for another second, and Microsoft's agent stumbled over it: [two primaries for a
second](postmortems/26-two-primaries-for-a-second.md).

## A replica is not a backup

It applies a mistake as fast as everything else. Against that there is a copy that stays 30 minutes behind, and the
backups: [backups.md](backups.md).

A disk that returns something else than what was written is a different matter. The replicas notice it by the page's
checksum, and get the page from each other, usually before anybody sees more than one error:
[damaged-page](runbooks/damaged-page.md).

## Database mirroring

Many older systems still use it. It is the grandfather of availability groups, and Microsoft has said for years that it
will be removed and that new systems should not use it. It does not exist on Linux, so **the lab does not have it**. But
what it does is here under other names, and the endpoint of an availability group is still called `DATABASE_MIRRORING`:

| Database mirroring | Availability group |
|---|---|
| Principal and mirror | Primary and up to eight secondaries |
| One database. Several databases fail over one by one, and an application that needs two can end up with one on each server | A group of databases that always move together |
| High safety, `SAFETY FULL` | `SYNCHRONOUS_COMMIT` |
| High performance, `SAFETY OFF` | `ASYNCHRONOUS_COMMIT` |
| The witness, a third server that only votes. Without it there is no automatic failover | The cluster and its majority |
| `ALTER DATABASE x SET PARTNER FAILOVER` | `ALTER AVAILABILITY GROUP x FAILOVER`, or the cluster's own command on Linux |
| `SET PARTNER FORCE_SERVICE_ALLOW_DATA_LOSS` | `FORCE_FAILOVER_ALLOW_DATA_LOSS` |
| `Failover Partner=` in the connection string | A listener, one name for all |
| The mirror cannot be read, except through a database snapshot | Secondaries can be read |
| A page that is damaged comes from the partner | The same |

The way from one to the other, in short: join the two servers in a cluster, remove the mirroring, make a group with the
principal as its primary, and let the mirror join. When mirroring is removed the mirror's database is left in the state
`RESTORING`, and with every log backup since then it can join as it is. In Standard Edition it is a *basic* availability
group with one database and two replicas, which is what mirroring was. Applications need a new connection string, and
that usually takes longer than everything else. All of this is from Microsoft's documentation and not from a trial.

## The other ways, and where they are

| | Protects against | Here |
|---|---|---|
| Availability group | a server, its disk, its updates | `sql1` to `sql3` |
| Log shipping | the same, but slower and with a person who decides; with a delay also against mistakes | The delayed copy on `sql4`: [backups.md](backups.md) |
| Failover cluster instance | a server, but not its disk, which both share | Not here. It needs shared storage |
| Replication | nothing. It brings chosen tables to another database | The website: [replication-and-warehouse.md](replication-and-warehouse.md) |
| Backups | everything, slowly | [backups.md](backups.md) |
