# The replicas do not have the same logins

Alert: `LoginsDiffer`

Databases are replicated, logins are not: they live in each server's own `master`. Somebody made or changed one on one
server only. Everybody can work today, and after the next failover somebody cannot get in.

## First

Look at the same list on all three and find the line that differs:

```bash
uv run opslab sql sql1 "SELECT name, type_desc AS kind, is_disabled AS disabled, CONVERT(varchar(34), sid, 1) AS sid FROM sys.server_principals WHERE type IN ('S', 'R') AND is_fixed_role = 0 AND name NOT LIKE '##%' ORDER BY name"
```

If the lists are the same, the difference is in a password or in a right. The audit knows who changed what:

```bash
uv run opslab sql sql1 "EXEC sec.ShowChanges"
```

## Then

- **It should be there:** put it into `db/instance/logins.sql.j2`, with a fixed SID like the others, and bring it to
  every server at once. Two logins of the same name with different SIDs are two different people for a database.

```bash
uv run opslab servers
```

- **It should not be there:** `DROP LOGIN` on the server that has it. If SQL Server refuses with error 15173, the login
  has granted a right to somebody, and that has to be revoked first.

The job "dba - users without a login" looks at the same thing from the other side: users of the databases that have no
login on this server.
