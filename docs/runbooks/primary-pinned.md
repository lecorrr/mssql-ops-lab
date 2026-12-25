# The cluster is held back

Alerts: `PrimaryPinned`, `MaintenanceModeLeftOn`

Somebody did planned work and did not finish it. Everything runs, and it will show at the next failure.

## First

Ask whether somebody is still working on it. If not:

## A rule from moving the primary was left behind

`pcs resource move` works by writing a rule that says "the primary belongs there". After a failover the rule would pull
it back, with a second outage.

```bash
uv run opslab shell sql1 "pcs resource clear ag_cluster-clone"
```

## The cluster is in maintenance mode

It watches nothing, restarts nothing and moves nothing. Let it look at everything afresh before it takes over again, or
it acts on what it knew before:

```bash
uv run opslab shell sql1 "crm_resource --refresh --resource ag_cluster && sleep 10 && pcs property set maintenance-mode=false"
```

## A server is on standby

`opslab status` shows it. It takes no part until it is told to:

```bash
uv run opslab shell sql1 "pcs node unstandby sql2"
```

The program's own commands clean up after themselves, also when they fail. What is left behind comes from work by hand,
or from a terminal that was closed in the middle.
