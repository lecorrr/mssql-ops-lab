# 20 The cancelled check

Every command in these pages was typed once more, exactly as it stands there. Two changes of the cluster in a row, each
after a page that promises that nobody notices anything, and then `opslab move`. In the next four minutes there was a
primary **twice, for twenty seconds each time**. Nobody was selling, and no alert went off.

## What happened

| Time | |
|---|---|
| 17:41:25 | The first change is done, and the cluster takes over again |
| 17:41:26 | It begins to check the health of the primary, `sql2`. That takes five seconds |
| 17:41:27 | The second change: the cluster is told to look away |
| 17:41:30 | It is told to look at everything afresh. For that it cancels the check that is still running |
| 17:41:42 | It may take over again. At once it stops the primary and makes `sql3` the new one. `sql2` has to stay away for a minute |
| 17:42:20 | `opslab move sql2` had waited until the cluster was idle. Now it orders the move |
| 17:42:34 | The cluster stops `sql3`, starts `sql2` and wants to make it the primary |
| 17:43:17 | SQL Server refuses: `sql2` does not have the latest sales yet. The cluster takes `sql3` again |
| 17:44:19 | The order still stands, so it stops `sql3` once more, and `sql2` refuses once more |
| 17:45:20 | After 180 seconds the command gives up and takes its order back |
| 17:45:45 | `sql3` is the primary, and stays it |

## Why

**The check.** To a cluster in the middle of its work, a check that was cancelled has the wrong result. It expected
"primary" and got nothing, so it wrote down a failure. It said nothing about that, and could do nothing about it while
it looked away.

The program has always waited before it tells the cluster to look away, for another reason, and that is why this never
happened to it. The page did not mention the wait.

**The move.** The cluster was idle, and that was all that the command had asked. Idle is not the same as ready: whoever
has just been the primary comes back only later. The cluster does not ask either. It stops the primary first.

## How it was noticed

The command said that `sql2` does not answer. The monitoring was silent: `NoPrimary` waited until there had been no
primary for 90 seconds in a row, and each time one came back for a moment it began to count anew.

## What has changed

- The page [change-the-cluster](../runbooks/change-the-cluster.md) begins with the wait. Tried without it, with the
  cluster kept from acting on what it counted: a failure 3 times out of 3. With it: 0 out of 5.
- `opslab move` waits until the server has everything, and otherwise refuses before anybody has noticed anything:
  `test_a_server_that_lacks_something_does_not_become_the_primary`. And it takes its order back after 90 seconds.
- `NoPrimary` adds up the seconds of the last five minutes in which nobody could confirm a sale. A primary that waits
  for a second server and has none counts too. For the numbers of these four minutes the old rule stays silent. The new
  one goes off after two and a half, and that is a test now.
