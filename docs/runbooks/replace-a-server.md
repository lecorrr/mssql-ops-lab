# Put a new server in the place of an old one

When a server is lost with its disk, or when nobody trusts its hardware any more. People go on working.

## First

The server must not be the primary. If it is:

```bash
uv run opslab move
```

## Then

```bash
uv run opslab replace sql2
```

What it does: if the old one still answers it is suspended first, so that nobody waits for it. A server that has died
cannot say goodbye, and that has cost about twelve seconds already. Then it throws the old one away, starts a new one
with the same name and address, installs the same build of SQL Server that the others run, and gives it the settings,
logins with the same SIDs, certificates and jobs. The server joins the group, and then the cluster. SQL Server copies
the databases from the primary by itself. The command waits until the cluster would take the new server as the primary,
too. At the end it looks whether the distributor still knows the publication of the website, because a new server with
an old name can make it forget: [how that happens](../postmortems/04-the-forgotten-publication.md).

For a large database the copy takes hours, and all that time the primary has to keep its log. Look at the free space of
its log disk before, and have log backups running.

`sql4` can be replaced the same way. The list of its backups comes back from the store, the website's copy and the
warehouse are filled from the group, and the delayed copies are restored.

Drills: `uv run opslab drill new-server`, `uv run opslab drill recovery-lost`
