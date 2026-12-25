# Nobody is watching

Alert: `MonitoringBlind`

The program that asks the servers does not answer. All other alerts are silent now, and that means nothing.

## First

Look at the servers yourself. This does not need the monitoring:

```bash
uv run opslab status
```

## Then

```bash
docker compose ps --all sql-exporter prometheus alertmanager
```

```bash
docker compose logs --tail 40 sql-exporter
```

```bash
docker compose up --detach --wait sql-exporter prometheus alertmanager
```

If it says that a login failed, the password of `monitoring` differs between the servers and `secrets/`.
`uv run opslab servers` repairs that.

## What this alert cannot do

If the computer that runs the monitoring is off, nobody sends this mail. Something outside has to notice that. In a
company it is a second, very small monitoring in another place that expects a sign of life.
