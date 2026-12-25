# Runbooks

One page for every alert, and one for every planned job that can go wrong. Each begins with what the alert means and
with the first step. The mail that an alert sends names its page.

`opslab` is this repository's own program. Type `uv run opslab …` in the repository, or activate `.venv` once. Times are
UTC everywhere: in the alerts, in SQL Server and on these pages.

Commands that change the lab take turns. If one refuses because another is at work, wait for that one: two repairs at
once are worse than none.

**Always first:** one look at everything. It says who answers, who is the primary, how old the backups are and what else
is alerting.

```bash
uv run opslab status
```

## Nobody can work

| What | Page |
|---|---|
| There is no primary, or the cluster has no majority | [no-primary](no-primary.md) |
| One server does not answer | [server-down](server-down.md) |
| Two of the three are gone | [two-servers-gone](two-servers-gone.md) |
| All three are gone, with their disks | [all-servers-gone](all-servers-gone.md) |
| It works, but far too slowly | [slow](slow.md), [blocking](blocking.md) |

## Work was lost, or could be

| What | Page |
|---|---|
| Somebody changed or deleted the wrong rows | [undo-a-mistake](undo-a-mistake.md) |
| The primary confirms work that nobody else has | [commits-alone](commits-alone.md) |
| A replica does not have everything | [replica-not-synchronized](replica-not-synchronized.md) |
| A page on a disk is damaged | [damaged-page](damaged-page.md) |
| There is no fresh backup | [backup-too-old](backup-too-old.md) |
| A log backup is missing | [backup-chain-broken](backup-chain-broken.md) |
| A test restore did not work | [restore-drill-failed](restore-drill-failed.md) |
| The register totals do not agree with the movements | [register-totals](register-totals.md) |

## It will hurt later

| What | Page |
|---|---|
| The cluster would not fail over, or to one server only | [primary-pinned](primary-pinned.md) |
| The replicas have different logins | [logins-differ](logins-differ.md) |
| A disk or a log fills up | [disk-full](disk-full.md), [log-full](log-full.md) |
| The delayed copy is late or held | [delayed-copy](delayed-copy.md) |
| A job did not run | [job-failed](job-failed.md) |
| The warehouse or the website is behind | [warehouse-load](warehouse-load.md), [replication-behind](replication-behind.md) |
| Settings differ from the repository | [settings-changed](settings-changed.md) |
| A certificate expires | [certificate-expires](certificate-expires.md) |
| Nobody is watching | [monitoring-blind](monitoring-blind.md) |

## Planned work

| What | Page |
|---|---|
| Move the primary to another server | [move-the-primary](move-the-primary.md) |
| Update SQL Server | [update-sql-server](update-sql-server.md) |
| Change a setting of the cluster | [change-the-cluster](change-the-cluster.md) |
| Put a new server in the place of an old one | [replace-a-server](replace-a-server.md) |
