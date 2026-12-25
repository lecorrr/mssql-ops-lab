# A certificate runs out

Alert: `CertificateExpires`. Or `uv run opslab verify` says so.

There are two kinds. SQL Server knows the first and warns about it. It does not know when the second runs out, so
`opslab verify` looks at that.

## The servers' certificates, valid for 700 days

Every client checks them. Without a valid one nobody can connect.

```bash
uv run opslab secrets --renew
```

```bash
uv run opslab servers
```

`sql4` restarts at once. The other three take the new certificate with their next restart, one after the other, and
nobody has to stop working for it:

```bash
uv run opslab patch --to same
```

```bash
docker compose restart s3
```

## `endpoint_certificate` and `backup_certificate`, valid for ten years

- **endpoint:** the replicas know each other by it. SQL Server only checks the date when a certificate is created or a
  connection is made. Make a second one, give it to all replicas, then change the endpoints one server after the other.
- **backup:** it encrypts the backups. SQL Server refuses to make a backup with one that has run out, but still restores
  with it. Make a new one beside it and **never delete the old one**: without it the old backups are only noise.

Whatever you make, copy `secrets/` to another disk afterwards.
