# The website shows old states

Alert: `WebsiteBehind`

The states of the repair orders go from the group to the website's database by transactional replication. Once a minute
a heartbeat goes the same way, and the last one is more than five minutes old. If this lasts, the log of `service`
cannot be used again either: [log-full](log-full.md).

## First

Three agents carry the changes: one reads the log, one delivers, and one makes the first copy. What do they say?

```bash
uv run opslab sql sql4 "SELECT TOP (20) J.name, H.run_date, H.run_time, H.message FROM msdb.dbo.sysjobhistory AS H INNER JOIN msdb.dbo.sysjobs AS J ON J.job_id = H.job_id INNER JOIN msdb.dbo.syscategories AS C ON C.category_id = J.category_id WHERE C.name LIKE N'REPL-%' ORDER BY H.instance_id DESC"
```

```bash
uv run opslab sql sql4 "SELECT TOP (10) time, error_code, error_text FROM distribution.dbo.MSrepl_errors ORDER BY time DESC"
```

| What | What to do |
|---|---|
| The group has failed over a minute ago | Wait. The agent that reads the log tries again once a minute |
| "The publisher is inactive", error 54057 | The distributor has been made anew, and nobody told it that the replicas are allowed to publish. Start again, see below |
| There are no agents at all, and no errors | A server has been replaced, and the distributor has forgotten the publication together with the old one: [how that happens](../postmortems/04-the-forgotten-publication.md). Start again, see below |
| A row was not found at the subscriber | Somebody has changed the website's copy. Start again, see below |
| A login or a connection | `uv run opslab servers` |

## Start again

It forgets everything that was on its way and makes a new copy. The website shows the old states until then:

```bash
uv run opslab replicate
```

After the databases of the group came out of a backup this is always necessary. The distributor remembers a log that no
longer exists.
