# The primary confirms work that no other server has

Alert: `CommitsAlone`

The group normally confirms a commit only when a second replica has it on its disk
(`REQUIRED_SYNCHRONIZED_SECONDARIES_TO_COMMIT = 1`). That promise is off. If the primary dies now, confirmed sales are
gone.

## First

Is somebody bringing back a group or adding a large database at this moment? `opslab recover three sql3` turns the
promise off while there is no complete second copy, and turns it on again itself. Then there is nothing to do but to
wait.

If nobody is, turn it on:

```bash
uv run opslab sql trade-ag --database master "EXEC sys.sp_set_session_context @key = N'external_cluster', @value = N'yes'; ALTER AVAILABILITY GROUP trade_ag SET (REQUIRED_SYNCHRONIZED_SECONDARIES_TO_COMMIT = 1)"
```

Without at least one synchronized secondary nobody can write from then on, so look at `opslab status` before.

## Then

The cluster sets this back to 1 by itself, about half a minute after it is in charge. If it stayed at 0, the cluster is
probably still told to do nothing: [primary-pinned](primary-pinned.md).
