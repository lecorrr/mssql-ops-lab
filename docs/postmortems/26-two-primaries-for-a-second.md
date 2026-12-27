# 26 Two primaries for a second

The primary lost its power, another server took over, and a minute and a half later the first one came back. Three
seconds after that the new primary, with which nothing was wrong, **gave up its role**. Nobody could sell for 38
seconds, for the second time.

## What happened

The drill `power-cut` had always passed. This time it ended with "Nobody could sell 2 times, and 1 was expected". The
log of `sql3`, the new primary:

| Time | |
|---|---|
| 14:57:06 | `sql2`, the primary, has no power |
| 14:57:35 | `sql3` is the primary |
| 14:58:32 | The cluster sees `sql2` again |
| 14:58:35 | A health check begins on `sql3`. Microsoft's agent asks the cluster who the primary is, and gets two names: `sql3` and `sql2` |
| 14:58:40 | "Replica is PRIMARY", "Current master is sql3 sql2", "Offlining replica" |
| 14:58:46 | The cluster has no primary, and chooses `sql2` |
| 14:59:18 | People can sell again |

## Why

When a server dies, Pacemaker notes that it is gone. It keeps the list of what ran there, and it does not take back that
the server had joined the others. While the server is away that does no harm. When it comes back it counts as present at
once, and until it has said what really runs there the old list is true again. That is about a second.

The agent expects one name. It compares the whole answer with its own, finds a difference, and concludes that somebody
else has the role.

A cluster with fencing does not have this: after a server has been switched off, Pacemaker deletes all that it knew
about it. There is [no fencing here](../high-availability.md#what-is-missing-here-fencing).

## How it was missed

The primary is checked every 15 seconds, and only a check that begins in that one second hears two names. If the server
that died was also the one that coordinates the cluster, there is no such second at all, because its successor writes
the state of all servers anew. So the drill passed again and again, and nobody could have known that it was luck.

Then the second was hit on purpose: once by timing the return of the dead server, and once by starting the health check
by hand while there were two names. Both times the new primary gave up its role, as in the drill.

## What has changed

- `/usr/local/sbin/crm_resource` stands in front of the command that the agent asks. While the answer has two primaries
  it asks again, for up to ten seconds: `infra/ansible/roles/cluster/files/crm_resource.sh`. The agent itself stays as
  Microsoft delivers it, and an update of it takes nothing away.
- With the script, health checks that were started by hand in that second heard one name, and the new primary kept its
  role (two tries of two).
- `test_a_primary_that_comes_back_does_not_count_beside_the_new_one` takes the agent's own question from its code and
  asks it of a copy of the cluster's state that has an old record.
