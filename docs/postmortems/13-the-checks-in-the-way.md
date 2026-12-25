# 13 The checks that were in the way

A primary that hung cost **124 seconds** without sales, twice as much as promised, and when it was over the same server
was the primary again. The first repair looked good, was written down on this page, and **was luck**.

## What happened

The drill `hung-server` stops the process of SQL Server without ending it. The cluster noticed after 34 seconds, asked
the server to give up its role, waited, and killed it. So far that was the plan. Then nothing happened for 45 seconds,
until systemd had started SQL Server again on the same machine, and that machine got the role back. If there had been a
reason for the hang, it would have hung again.

## Why

Two things, and both are defaults.

**The cluster repairs where something breaks.** To Pacemaker "recover" means: stop it here, start it here. Two other
servers with all the data stood beside it, and nobody had told it that one failure is enough to prefer them
(`migration-threshold`).

**Nearly every step had to wait for a health check.** One check takes about six seconds, and while it runs on a server
the cluster can do nothing else there. Microsoft's agent suggests two for each secondary: one every ten seconds, and one
every twelve. So on a secondary there was hardly a moment without one. This was so in *every* failover, not only in this
one. Nobody had asked, because the others were within the promise.

## The repair that was luck

One check for each role was left, and a secondary got its check only every 30 seconds: "it protects nobody who is
working". The next power cut cost 41 seconds instead of 52, and that went onto this page.

The one after that cost **62 seconds**, more than promised. The log showed a new primary after 28 seconds, and after
that the other secondary did nothing for 35 seconds. The reason is in the source of the agent: after each promotion it
takes the other secondaries offline on purpose, and what brings them back is *their next health check*. Until then no
commit gets its second copy. The check that protects nobody is the one that everybody waits for. With 30 seconds between
two of them the outage was somewhere between 40 and 70 seconds long, and which it was depended on the moment.

## What has changed

Seconds without sales, with the checks that the agent suggests (one run each) and now (five runs each):

| The primary | Then | Now |
|---|---|---|
| loses its power | 52 | 41 to 46 |
| hangs | 124 | 66 to 80 |
| is cut off from the others | 45 | 44 to 48 |
| is moved on purpose | 37 | 24 to 25 |

The right column also has in it what was found [two pages further on](15-the-cluster-that-took-its-time.md). For a
primary that is cut off nothing was won.

- `migration-threshold=1`: a server whose check has failed is left alone for a minute, and another one takes over.
- One check for each role, and often: the primary every 10 seconds, a secondary every 11. That is a little more than the
  agent sleeps before each promotion, so no check falls due in that time.
- `uv run opslab drill power-cut --times 5` repeats a drill, and the pages show the middle run and how far apart the
  others were. One run is not a measurement.
- The drill fails if the server that hung is the primary again, and
  `test_the_cluster_has_one_check_for_each_role_and_a_secondary_has_it_often` fails if somebody saves on these checks
  once more.
- The page on [high availability](../high-availability.md) had said "there is not much to gain". It was written from the
  list of steps, and not from the log with the time of each of them.

## Five runs that were one

For a while the table above said 42 to 43 seconds for a power cut, and five runs so close together looked like proof.
Then the next five lay between 42 and 47, after a change that had nothing to do with it. The log had the reason: in four
of these a health check had just begun on one of the other servers, and that has to end first.

The drill waits until the lab is well again and then begins the next run, always after the same few seconds. But the
checks go by a clock, too. So every run met them at nearly the same moment, and what had been measured five times was
one case.

Now each run begins at a random moment between two checks, and the numbers above are from then. They lie further apart,
and they are what a real power cut would find.
