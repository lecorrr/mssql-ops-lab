# A page on a disk is damaged

Alerts: `DamagedPages`, `PagesRepaired`. Error 55061 from the job "dba - integrity".

SQL Server read a page and its checksum was wrong. Disk, controller, driver or memory returned something else than what
was written.

## `PagesRepaired`: nothing is lost

Another replica had the page, SQL Server fetched it within seconds, and nobody noticed. The query that met it got error
824 once. The disk is the same as before, though, and there will be more.

1. Look for more damage on this server, now and not on Sunday:

```bash
uv run opslab sql sql2 "EXEC maint.CheckDatabases N'trade'"
```

2. Have the hardware checked: the disk's own counters, the controller's log, the kernel's log.
3. If there is more than one page, do not wait for the hardware: [replace-a-server](replace-a-server.md). If it is the
   primary, move that away first: [move-the-primary](move-the-primary.md).
4. When the disk is checked or replaced, forget the old pages. The alert ends with this, so it comes last:

```bash
uv run opslab sql sql2 "DELETE FROM msdb.dbo.suspect_pages WHERE event_type IN (4, 5)"
```

## `DamagedPages`: not repaired yet

```bash
uv run opslab sql sql2 "SELECT DB_NAME(database_id) AS name, file_id, page_id, event_type, error_count, last_update_date FROM msdb.dbo.suspect_pages"
```

- **A database of the group:** reading the page again usually brings the good one. `EXEC maint.CheckDatabases` does
  that, and the alert becomes `PagesRepaired`.
- **`dwh` on `sql4`:** restore it with `bak.RestoreCopy`, or load it again from the trade system.
- **`master` or `msdb`:** they are backed up on every server for itself. Replacing the server is usually faster.

## Do not

Do not run `DBCC CHECKDB` with `REPAIR_ALLOW_DATA_LOSS`. It makes the database consistent by throwing away what does not
fit. With two more replicas and the backups there is always a better copy.

Drill: `uv run opslab drill damaged-page`

<!-- measured: drill damaged-page -->
| After | What happened |
| --- | --- |
| 0.0 s | page 106040 of trade on sql2, a secondary, is not what was written there |
| 2.1 s | readers got error 824, then the page was whole again |
| 0.0 s | page 106040 of trade on sql1, the primary, is not what was written there |
| 2.1 s | readers got error 824, then the page was whole again |
| 18.2 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->
