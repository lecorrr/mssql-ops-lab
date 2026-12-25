# 17 The recovery that nobody needed

A command for the worst day ran on a good one. For **13 minutes nobody could have sold anything**.

## What happened

Every command in the documents was to be tried. A script had made a list of them, and those that only read were chosen
by their number. Then a page got one more command, the list was made again, and all numbers after it moved on by one. So
24 commands ran, four at a time, and most of them were not the ones that had been chosen.

One of them was `opslab recover three sql3`. It is the last step after two servers are gone: it empties the others and
fills them again from the one that is left. Nobody was gone. It took the group away from `sql1`, which was the primary,
and from `sql2`.

| Time | |
|---|---|
| 14:20 | The commands start |
| 14:21 | There is no primary any more |
| 14:23 | The mail `NoPrimary` arrives |
| 14:27 | Somebody looks |
| 14:30 | `opslab recover from-store` begins |
| 14:34 | People could work again, with the data of 14:17 |

## Why

- **The command believed what it was told.** It is meant for a server that works alone, and did not check whether it
  does.
- **It did not ask.** Others did: `opslab replace sql2` was on the list too and refused, because nobody was there to say
  yes.
- **Nothing kept two commands apart** that change the lab at the same time.
- **The way out was the wrong one.** `sql1` still had everything, open and in no group. Built around it, the group would
  have lost nothing. The runbook did not know this case.

## What the second try showed

So the group was dropped once more, on purpose and with people selling, to find the better way. It showed three more
mistakes. The rebuild had left the old cluster running, and that took a server offline while it was being filled. The
program then waited 15 minutes for a copy that SQL Server had long given up. And no alert said that a replica had no
copy at all, because such a replica has nothing to say.

## What has changed

- `opslab recover three …` asks, and refuses unless that server works alone and nobody can work on another. So does
  everything else that deletes a database: `test_nothing_is_deleted_when_nobody_is_there_to_agree`.
- Commands that change the lab take turns: `test_two_commands_do_not_change_the_lab_at_the_same_time`.
- The old cluster is switched off on all three servers before the first database is dropped:
  `test_the_old_cluster_is_off_before_a_database_is_dropped`.
- A copy that was given up is said after a minute, and [the page about it](../runbooks/replica-not-synchronized.md) says
  how to order it again.
- `ReplicaNotSynchronized` asks the primary about all replicas. And `NoPrimary` does not end any more because the last
  server has fallen silent, as it did here.
- [no-primary](../runbooks/no-primary.md) knows the case, and the drill `group-dropped` rehearses it.
