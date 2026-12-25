# 11 The ignored stop

SQL Server was restarted a few seconds after its first start. The restart **hung for five minutes**.

## What happened

A new server was installed, and a setting that needs a restart was changed right after that. `systemctl restart` did not
come back. The service was in the state "deactivating", and the process ran on as if nothing had happened. A second
signal ended it at once.

## Why

systemd stops a service with a signal. In the first seconds after its start SQL Server ignores that signal: it neither
stops nor remembers it. systemd believes that a service is running as soon as the process exists. So it is allowed to
send the signal in exactly these seconds.

In daily work this happens when a cluster starts a server and changes its mind, or when a script does two restarts in a
row.

## What has changed

- A small addition to the service, `ExecStartPost`, waits until SQL Server accepts logins. Only then is it "running" for
  systemd, and nothing stops it before that: `infra/ansible/roles/engine`.
- All settings that need a restart are made before the first start, so a new server needs no second one.
- `dtexec` of Integration Services does the same, and SQL Server cannot stop before a load that writes to it.
  `make stop` in the wrong second took 92 seconds instead of 11. Now a load gets ten seconds, and what it has not
  finished is done again by the next one.
