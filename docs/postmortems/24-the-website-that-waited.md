# 24 The website that waited

One server was gone, the other two went on, and that is what three replicas are for. But the website **stood still**.
For as long as the server was away it showed no change of any repair order, and it would have gone on like that for
ever.

## What happened

It was noticed by accident, because `make verify` was asked while a server was missing. Then it was measured:

| Time | |
|---|---|
| 02:49:59 | `sql1` is stopped, a secondary. The other two are complete and go on |
| 02:54:04 | The agent that reads the log writes into its diary: "Replicated transactions are waiting for next Log backup or for mirroring partner to catch up" |
| 03:00:45 | The alert `WebsiteBehind` |
| 03:01:03 | The website is eleven minutes behind. Two log backups have been made in this time and have changed nothing. Trace flag 1448 is switched on by hand |
| 03:01:16 | The website has everything. `sql1` is still away |

After a power cut of the *primary* it is a little different. The new one has never heard from the old one, and the
website gets its changes with every log backup, five minutes late at worst.

## Why

It is on purpose. Replication sends only what is on all replicas already. Otherwise the website could know of a change
that is lost in a failover, and the next primary would not know it. But a replica that is gone confirms nothing, and
nobody has told replication when to stop waiting.

With trace flag 1448 it waits only for those that are synchronized. That is the rule for sales as well, so the website
still never knows more than the next primary.

## How it was missed

All drills end with a look at the website. But at their end the server is back.

## What has changed

- The flag is in the `mssql.conf` of all replicas, because each may become the primary:
  `test_the_website_does_not_wait_for_a_replica_that_is_gone`.
- The drill `power-cut` looks at the website while the server is still away. Without the flag it fails.
- [The page about old states on the website](../runbooks/replication-behind.md) has the sentence from the diary, and
  what to do about it.
