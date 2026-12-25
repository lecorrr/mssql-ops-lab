# 21 The copy that nobody made

A replica went down while it was getting its copy of a database. The runbook had a command for that, and **it did
nothing**. Then the server was replaced, as the runbook says at the end. The new one joined the group and **got neither
of the two databases**. There was no error anywhere.

## What happened

| Time | |
|---|---|
| 19:58:12 | The primary begins to copy `trade` to `sql2` |
| 19:58:15 | SQL Server on `sql2` is killed, as a power cut would do it. Twelve seconds later it is up again, with half a copy |
| 19:59:17 | Half a copy is dropped and a new one is ordered. The answer is "Done", and nothing comes |
| 20:01:24 | The primary's own list still says that it is copying, for three minutes now. That is ended by hand, and the copy is ordered once more. It is there after eight seconds |
| 20:02:38 | The same again, and this time the whole server is replaced: `opslab replace sql2` |
| 20:06:37 | SQL Server is installed, and the new server belongs to the group. It has no database, and none is coming |
| 20:07:48 | The old copy is ended by hand. Both databases are there after eight seconds |

## Why

The primary does not notice that whoever gets a copy has gone. Its list says SEEDING until somebody ends that. And as
long as it does, SQL Server makes no other copy for this replica: not of the same database, not of another one, and not
for a new server that has the same name.

The page had only been tried for the other case, in which SQL Server itself has given up. There the command works,
because nothing is on the list any more.

The command would have waited for ten hours. That is its limit for databases that take so long, and until then it would
have said nothing.

## The second promise

With that repaired, the command ended after three minutes: "`sql2` has everything and could take over". It could not.
For two more minutes the cluster would have refused to make it the primary, and a power cut would have found one server
that can take over where people believed that there were two.

The cluster looks at a new server as soon as it sees it, and that was a second before the server had the login of the
cluster's agent. The agent could not even ask SQL Server. The cluster took that for a failure, and it does not look
again before its next round, which comes every two minutes. Until now the server was on standby during the installation,
so that a failure would not count. But that does not keep the cluster from looking.

## How it was noticed

Somebody cut a copy off on purpose, and then typed the commands of the page as they stand there. The two minutes were
noticed by a test that wanted to move the primary right after the replacement.

## What has changed

- `opslab replace sql2` ends the old copies when the old server is gone, before the new one comes:
  `test_what_the_old_server_was_getting_is_forgotten_before_a_new_one_comes`.
- Whoever waits for a copy hears after a minute that nobody makes it:
  `test_a_copy_that_nobody_makes_any_more_ends_the_waiting`. The replica can be asked. While it is getting a copy it has
  an entry about it, and after a restart it has none. The first version of this check compared times instead: the
  replica had started later than the copy. But every new server does that, and with a large database the check would
  have stopped a healthy replacement in the middle.
- [The page](../runbooks/replica-not-synchronized.md) says how to see it, and orders a copy with two commands. The first
  one ends what the primary may still be waiting for.
- A new server joins the group first and the cluster last. When the cluster looks at it for the first time, everything
  is there.
- "Could take over" is now what the cluster says. Its own plan has points for every server that it would make the
  primary, and `opslab replace sql2` waits for them. So does `opslab move`:
  `test_a_server_that_the_cluster_would_not_take_yet_is_waited_for`.
