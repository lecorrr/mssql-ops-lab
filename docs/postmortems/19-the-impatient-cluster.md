# 19 The impatient cluster

The computer on which this lab was being built was switched off with everything running, and came back an hour later.
`make start` brought all of it back, and nothing was lost. But **it was four minutes until people could sell again**,
because the cluster kept killing what it was waiting for.

## What happened

| After | |
|---|---|
| 0:20 | SQL Server and the cluster start on all servers in the same moment |
| 0:50 | The cluster asks SQL Server how it is. Nobody answers |
| 1:20 | It has asked for half a minute, takes SQL Server for one that hangs, and kills it on two of three servers. They were a second away from being ready |
| 1:30 | They start again, do not answer at once, and are killed again |
| 2:00 | The third one is to be the primary. It may not: alone it cannot know whether it has the latest sales |
| 2:40 | The other two are up at last |
| 4:00 | The cluster tries again, and people can sell |

## Why

SQL Server reads 1.3 GB before it answers for the first time. Most of that is usually still in the computer's memory,
and then it takes ten seconds. After a power cut all of it comes from the disk, for four servers at once, and that took
58.

If a server does not answer, the cluster has to assume that it hangs and still is the primary, and kills it. That is
right, and the drill `hung-server` shows what it is good for. It is wrong for a server that has only just begun.

## How it was noticed

By the clock. In the end everything was green, and the command said that it had worked.

## What has changed

- The cluster starts after SQL Server, on every server and at every boot: `test_the_cluster_starts_after_sql_server`.
- Tried again with an empty cache, and with servers that can read no more than 22 MB a second, as on that day. With the
  old order all three were killed, and people could sell after 3 minutes and 8 seconds. With the new one nobody is
  killed, and it is 2 minutes and 17 seconds, twice.
- The first version of this repair was worse than the fault. If SQL Server died while it was starting, its service
  waited ten minutes for it to be ready, and only then started it again. The comparison showed that, and
  `test_nobody_waits_for_a_sql_server_that_has_died` keeps it that way.
- `make start` gave a server 90 seconds and then called it broken. It waits as long as the server itself now, and says
  what for.
- One more wait was found later. After all three have been off nobody is in charge of the cluster, and each server
  waited 20 seconds for whoever is, before they chose somebody. Now it is five:
  `test_the_cluster_does_not_take_its_time`.

## The false alarm that came with it

The job behind the delayed copies said that a log backup was missing. None was. There had just been no new one for an
hour, and to see whether there are later ones the job compared their numbers in the log. The store still had backups of
a database that had been replaced since, and its numbers were higher.

It goes by the time now: `test_nothing_new_for_a_while_is_not_a_gap`. The other way round was worse, and nobody had
noticed it yet. If the numbers of the new database are lower, the copy of the old one waits for ever and says nothing:
`test_a_copy_of_a_database_that_was_replaced_does_not_wait_for_ever`.
