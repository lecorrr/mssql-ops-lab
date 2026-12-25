# 07 The second outage

A server that had lost its network got it back. The cluster then **moved the primary role back** to that server, and
sales stopped for a second time.

## What happened

The primary was cut off from the other two. One of those became the primary after about 30 seconds, and nothing was
lost. Then the network was repaired. Instead of taking the server back quietly as a secondary, the cluster planned to
move the primary role to it, and took the listener's address away for six seconds. In another run it restarted a healthy
secondary, and the primary had nobody left to confirm its commits.

## Why

Pacemaker gives each server a score for the primary role. The server that was cut off still had the score of a
primary, 20. The new primary had only 10, because it gets its 20 only with the first health check in its new role. When
the two met again, the old one won.

Pacemaker also thinks nothing of moving a running resource, unless it is told that staying has a value. That value is
called `resource-stickiness`, and the version of `pcs` that Ubuntu 22.04 has does not set one.

## What has changed

- `resource-stickiness=100` in `infra/ansible/roles/cluster/files/cluster_resources.sh`. What runs, stays where it runs.
- Every drill with cashiers counts the pauses of more than five seconds, and fails if there are more than it expects.
  For `cut-off`, which repairs the network while they are selling, that is one.
