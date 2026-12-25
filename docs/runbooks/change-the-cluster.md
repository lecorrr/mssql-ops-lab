# Change a setting of the cluster

A changed parameter of a resource makes Pacemaker restart that resource. For the group that means: all three replicas
stop and start. The first time this was done here with `pcs resource update` nobody could sell for 75 seconds, for a
changed timeout. [The whole story](../postmortems/01-a-changed-timeout.md).

## So

Wait until the cluster has nothing left to do, and tell it to look away:

```bash
uv run opslab shell sql1 "crm_resource --wait && pcs property set maintenance-mode=true"
```

Do not leave out the wait, least of all for the second change in a row. A health check that is cut short here counts as
a failed one, and the cluster acts on it as soon as it takes over again: [the cancelled
check](../postmortems/20-the-cancelled-check.md).

Change it, let the cluster look at everything afresh, and then let it take over again:

```bash
uv run opslab shell sql1 "pcs resource update ag_cluster op monitor interval=10s timeout=40s role=Master"
```

```bash
uv run opslab shell sql1 "crm_resource --refresh --resource ag_cluster && sleep 10"
```

```bash
uv run opslab shell sql1 "pcs property set maintenance-mode=false"
```

The role says which of the two checks is meant, that of the primary (`Master`) or that of a secondary (`Slave`). Two
checks with the same interval are refused.

Measured with sales running: the longest pause was 0.15 seconds. While the cluster looks away there is no failover, so
do not leave it like that. An alert reminds after half an hour.

A new installation gets its settings from `infra/ansible/roles/cluster/files/cluster_resources.sh`. Change them there
too.

## Settings of corosync

The time after which a silent server counts as gone is `cluster_token_ms` in
`infra/ansible/roles/cluster/defaults/main.yml`. `uv run opslab servers` brings it to all three, and they take it on
without a restart.
