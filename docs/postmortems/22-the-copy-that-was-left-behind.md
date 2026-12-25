# 22 The copy that was left behind

`make stop` gives the computer its memory back, and `make start` goes on where it was. This time it did not. After
eleven minutes it said that **one replica lacks a database**, and nothing that was known here brought it back. Nobody
who sells would have noticed: two of the three copies were complete.

## What happened

| Time | |
|---|---|
| 22:41:02 | SQL Server is up on all three servers. `sql3` was the primary before. It has no role now, because only the cluster may give it one. The other two are secondaries, as before, and ask `sql3` for the latest log |
| 22:41:33 | The cluster is ready and makes `sql2` the primary |
| 22:41:39 | `service` on `sql1` hears that it is a secondary again |
| 22:41:55 | Both databases on `sql2` hear that they belong to the primary now, 22 seconds after their server |
| 22:41:56 | `trade` on `sql1` notices that there is a new primary, and catches up. `service` does not |
| 22:51:39 | `make start` gives up: "Not synchronized after 600 s: service on sql1" |

The next start, after the computer had been off for twenty minutes, ended the same way.

## Why

A secondary that starts asks the primary that it knows. After a stop of all servers that one is there, but it has no
role, so it does not answer, and every question takes ten seconds. A database that waits for an answer hears of nothing
else. So `sql2` was the primary for 22 seconds before its databases knew. In exactly this time `service` on `sql1` was
sent to look for its primary. There was none to be found yet, and SQL Server did not send it a second time.

That alone could have been repaired. But a moment later came the next log backup. As long as a replica is behind, the
primary keeps the log for it. After a start of all servers it does not know yet that somebody is behind, so it kept
nothing, and what `service` on `sql1` lacked was gone. From then on nothing helped: not RESUME, not a restart, and not
to leave the group and join it again (error 1412). Only a new copy did, and that takes seconds here.

It is a matter of luck whether a start falls into this gap. To know how often, the three servers were stopped and
started again and again. The fourth start left both copies on one server behind.

## How it was noticed

`make start` does not say that it is done before all copies are complete. The alert `ReplicaNotSynchronized` would have
said it as well, but the monitoring was started last, so it was still off.

## What has changed

- Before its cluster starts, a secondary that is connected to no primary closes the group's databases. Then nobody asks
  the old primary any more, and the databases of the new one know their role after 0.1 seconds instead of 22. The
  cluster opens the others again. In ten starts, five after a stop and five after a power cut, no copy was left behind.
  A server that has a primary keeps its databases open:
  `test_only_a_server_without_a_primary_closes_its_databases_before_the_cluster_starts`.
- The drill `blackout` takes the power away from everything at once. There was none like it: each of the others leaves
  somebody who knows how things were.
- [The page](../runbooks/replica-not-synchronized.md) says how to see that a copy cannot catch up any more, and how to
  make a new one.
- The monitoring starts before the copies are waited for: `test_the_monitoring_is_there_when_a_copy_does_not_come`.
