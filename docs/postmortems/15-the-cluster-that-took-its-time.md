# 15 The cluster that took its time

Five power cuts, one after the other, with the same load. The outages were 42, 44, 45, **52 and 52 seconds** long. The
two long ones were not bad luck: when the servers had the most to do, the cluster slowed itself down on purpose.

## What happened

Before the cluster makes a server the primary, it asks every replica that is left how much of the log it has.
Microsoft's agent needs ten seconds for its answer, and sleeps for most of them. In three of the five failovers both
servers were asked at the same time. In the other two the second server was asked when the first one had answered, and
that was 20 seconds instead of ten.

## Why

Pacemaker reads the load average of its servers every 30 seconds. If it is above 1.6 for each processor on one of them,
the whole cluster does only one thing at a time, so as not to make it worse. That is meant for clusters with hundreds of
resources. This one has two, and they cost next to nothing.

On Linux a load average also counts those who wait for a disk. For a database server a high one is ordinary, and it is
highest right after a failure, when everybody connects again and reads. So the brake comes on when it hurts most.

## How it was noticed

Only because the drill was repeated. 45 seconds and 52 are both within the promise of 60, and one run of either kind
would have been written down and forgotten. Five of them fell into two groups, and that asked for a reason. The log had
it: `High CPU load detected: 6.610000`, and then `New throttle mode: high load`.

## What has changed

- `load-threshold=400%` in `infra/ansible/roles/cluster/files/cluster_resources.sh`, where the default is 80%. Five more
  power cuts: 42 to 43 seconds, and every time both servers were asked at once.
- Tried once more with each setting while the computer was kept busy on purpose, with a load average of 11 to 18 on four
  processors. With the old one the servers were asked one after the other, and it took 52 seconds. With the new one 47.
- `test_the_cluster_does_not_take_its_time` fails if the setting is gone.
- Here all servers are containers and see the load of the whole computer, so it happens more easily than on real
  machines. On those each server looks at its own load, and one busy server is enough to slow the others down.

## The other ten seconds

Later a move took 36 seconds, where 25 are usual, and nothing was busy. The cluster had asked everybody twice. Its log
showed that this does not happen to one failover out of many. After two of five starts of all servers it happened to
**every** one, until the next start.

The answers are numbers, and the agent keeps them in an attribute that is meant to stay in the cluster's memory. It says
so whenever it writes one: `--private`. But what kind of attribute it is gets decided by the first command that names
it. After a start that can be the agent's own command to delete the old number, and that one does not say it. From then
on every number goes into the cluster's configuration, the cluster sees a change, throws its plan away and begins to ask
from the start.

Each server names the attribute itself now, right after its cluster software has started and long before the agent does,
with the right word: `private-number.conf`. `test_the_cluster_asks_the_servers_only_once_before_a_promotion` failed
before the next start and has passed since.

## The setting that a new server did not know

Much later, right after `sql3` had been replaced, a move took 37 seconds. The servers had been asked one after the other
again, and the log had the old line again: `High CPU load detected: 6.740000`. With 400% that is not high at all.

A server that joins a running cluster asks for the settings at its start, when it has none yet. A moment later the
others send them, and `crm_attribute` shows the right value on every server. But the part of Pacemaker that watches the
load does not look again before one of the settings changes. Until then it works with the default, and one such server
slows down all three.

It was tried with a load average of 12: the server that had read the settings from its own disk said nothing, and the
two that had been replaced said "high". Then any setting was changed, and both were quiet with the same load.

So a new server is made to look again: at the end of its installation the time is written into a setting that means
nothing (`last-lrm-refresh`). `test_a_new_server_meets_the_cluster_last` watches the order of these steps.
