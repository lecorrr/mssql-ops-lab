# 27 The wrong one first

Two of three servers were alive, and one of them had every sale. That is all it takes, and still there was **no primary,
and there never would have been one again**.

## What happened

It showed while the cause of [the two primaries](26-two-primaries-for-a-second.md) was looked for: one server had just
come back and was still catching up when the next one lost its power. Then it was tried on purpose. A secondary is
suspended, as it is after its disk was full, and the primary loses its power:

| After | |
|---|---|
| 0 s | `sql1`, the primary, has no power. `sql3` has everything, `sql2` is behind |
| 20 s | The cluster tries `sql2`. SQL Server refuses: "One or more databases are not synchronized" (error 41142) |
| 36 s | The cluster tries `sql3`. Microsoft's agent refuses: "Not enough replicas are online to safely promote this replica: need 2 but have 1" |
| 101 s | The cluster tries `sql2` again |

And so on. A second try went the same way. The first time, by accident, it went on for five minutes, until somebody
ended it by hand. By then one of the two had failed four times and the other one five.

## Why

**The cluster does not know who is behind.** The agent gives ten points to every secondary that is well, and does not
say how complete its copy is. Between two with the same points it was `sql2` every time.

**Whoever fails is barred for a minute.** That is on purpose, and right for a server that hangs: [the checks that were
in the way](13-the-checks-in-the-way.md). But before a promotion the agent wants to hear from two servers which of them
knows the latest state of the group, and one that is barred says nothing. With three servers there is somebody else to
ask. With two, each of them gets its turn while the other one is barred.

## How it was missed

Every drill begins when all three replicas have everything. None asks what happens if one is behind when the next one
dies.

The page for this alert was no help either. "Let the cluster try again" was only the next round.

## What has changed

- `/usr/local/sbin/crm_master` stands in front of the command that the agent gives its points with. A server that is
  behind gets five instead of ten, so it is the last choice and not the first:
  `infra/ansible/roles/cluster/files/crm_master.sh`. SQL Server knows it on every replica, also when the primary is gone
  (`is_failover_ready`).
- The same two tries again: a primary after 26 and 27 seconds, as after any other power cut.
- `test_a_server_that_is_behind_is_the_last_choice` suspends a replica and looks at its points.
- [There is no primary](../runbooks/no-primary.md#two-servers-take-turns) says how to break the circle by hand. That was
  tried three times, and took 22 to 31 seconds.
