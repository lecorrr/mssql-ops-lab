# An instance, from nothing to working

What is decided before SQL Server is installed, what the lab has decided and why, and how a server gets there. All of it
is code: `infra/ansible` installs, `db/instance` and `db/dba` configure, and `uv run opslab servers` does both again as
often as you like. A server that was lost is made again from here in about three minutes.

## Questions that come first

| Question | Why it cannot wait |
|---|---|
| Which program will use it, and what does its vendor demand? | Collation, compatibility level and recovery model may be given |
| How long may it stand still, and how much work may be lost? | Decides whether there is one server or three, and how often the log is saved |
| How large will it be in three years, and how much of that is used every day? | Memory and disks are chosen for what is *used*, backups for what is *there* |
| Who connects, and from where? | Network, certificates, logins |
| Which edition? | Online rebuilds, readable secondaries and a group with more than one database need Enterprise |
| Which build? | The same on all servers, and a date for the next one |

The collation is the one that hurts most. It is chosen during the setup, it also holds for tempdb, and changing it later
means building the system databases anew.

## What is decided here

| Setting | Value | Why |
|---|---|---|
| Version | 2022, one exact build for all | `infra/packages.json` names the build and the checksum of each package |
| Edition | Developer | It can do everything that Enterprise can. It is free, and not for production |
| Collation | `Ukrainian_CI_AS` | The names in the trade system are Ukrainian, and sorting should put Є, І and Ї where they belong |
| Disks | `/sql/data`, `/sql/log`, `/sql/tempdb`, `/sql/work` | In production four disks: one that fills up does not stop the others, and the log is written in order while data is read all over the place |
| tempdb | one file for each core up to eight, all of one size | SQL Server fills the files evenly only if they are equally large |
| Memory | a limit for the process, and a smaller one for the buffer pool | Threads, backups and the group's own work need some beside the buffer pool. Without a limit SQL Server takes all there is |
| `max degree of parallelism` | 1 on the replicas, 2 on the recovery server | [performance.md](performance.md) |
| `cost threshold for parallelism` | 50 | The default of 5 is decades old |
| `backup checksum default` | on | A damaged page stops the backup, instead of being in every backup from then on |
| `remote admin connections` | on | The one connection that still works when the server has no threads left |
| Trace flag 1448 | on, on the replicas | Replication to the website goes on while a replica is missing: [the website that waited](postmortems/24-the-website-that-waited.md) |
| Network | encryption is forced, TLS 1.2, a certificate from the lab's own authority | Clients check the certificate. Nobody uses "trust server certificate" |
| `sa` | switched off | It exists on every SQL Server in the world, so it is the first name that is tried |

Every value with its reason is in `cfg.InstanceSetting` and `cfg.DatabaseSetting`. `cfg.Apply` sets them and `cfg.Drift`
compares them with what the server really does, once a minute through the monitoring. If somebody changes one by hand,
the alert `SettingsChanged` says which: [settings-changed](runbooks/settings-changed.md).

## In which order

1. The certificate of the backup store's authority. SQL Server reads its list of authorities once, when it starts.
2. The package, then the folders, the instance's certificate and `mssql.conf`.
3. The system databases, with the collation. This is the first start, and everything that needs a restart is already
   set.
4. An administrator with a name of their own. Then `sa` is switched off.
5. tempdb on its own disk, with one restart, before anybody uses the server.
6. Logins with the same SID everywhere. A database that moves to another replica brings its users along, and they find
   their login by its SID and not by its name.
7. The certificate that encrypts the backups, and the key to the store. Without this certificate no other server can
   restore anything, so it is in `secrets/`, and `secrets/` needs a copy elsewhere.
8. On the replicas the cluster and the availability group: [high-availability.md](high-availability.md).
9. The `dba` database with its jobs, which look after the rest.

That everything which needs a restart comes before the first start is not only tidier. A restart in the first seconds
can hang: [the ignored stop](postmortems/11-the-ignored-stop.md).

## The same on Windows

The lab runs on Linux, because a computer at home can have five of these servers and throw them away. Most of a DBA's
work is the same on both. This is what is different, from Microsoft's documentation and **not tried here**:

| Here | On Windows |
|---|---|
| apt package, `mssql-conf setup` | `setup.exe /Q /ACTION=Install /IACCEPTSQLSERVERLICENSETERMS`, best with a `ConfigurationFile.ini` that is kept in git |
| `MSSQL_COLLATION` | `/SQLCOLLATION` |
| `tempdb.sql` | `/SQLTEMPDBDIR`, `/SQLTEMPDBFILECOUNT`, `/SQLTEMPDBFILESIZE` |
| `memorylimitmb` in `mssql.conf` | Only `max server memory`: `/SQLMAXMEMORY` |
| the user `mssql` | A managed service account for each service: `/SQLSVCACCOUNT` |
| not needed | "Perform volume maintenance tasks" for the service: `/SQLSVCINSTANTFILEINIT=True`. Otherwise each new part of a data file is filled with zeros first, also during a restore |
| not needed | "Lock pages in memory" for the service, if the server has to share its memory with other programs |
| logins with passwords | Windows logins and groups, wherever the application allows it |
| Pacemaker and corosync | Windows Server Failover Clustering |
| nftables | Windows Defender Firewall |
| systemd, `journalctl -u mssql-server` | SQL Server Configuration Manager, the event log |

## Updates

One build, tried on the server that matters least, and then one server after the other while people work:
[update-sql-server](runbooks/update-sql-server.md). `uv run opslab patch --to installed` goes back again, which only
works within one major version. An upgrade to the next major version cannot be undone: a database that a newer version
has opened does not open in an older one, and its backups cannot be restored there.
