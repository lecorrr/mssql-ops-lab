# 04 The forgotten publication

A server was lost with its disk and a new one took its place. The group was complete again after 200 seconds and nobody
had noticed anything. But replication to the website was **switched off for good**, and no error said so.

## What happened

The new server got the name and the address of the old one, as it should. Then it was introduced to the distributor with
`sp_adddistributor`, because every replica has to know the distributor before it can publish. At that moment the
distributor deleted the publication, its three agents, and everything that was still on its way.

## Why

`sp_adddistributor` thinks that a publisher which introduces itself is new. It has the distributor clean up whatever is
there under the same name (`sp_MSdistpublisher_cleanup`). The publication had been made on a server called `sql1`, long
before a few failovers, and the server that was replaced was called `sql1` too.

The group's database still says that it is published. Nobody reads its log any more, so after some time that log cannot
be used again, and the disk fills up on all three replicas.

## How it was noticed

The next step of the script looks up the publication at the distributor and refuses to go on without one. That was luck.
What would have found it in daily work is the heartbeat, which is sent the same way once a minute: `WebsiteBehind` goes
off after ten minutes.

## What has changed

- `replication.deploy()` looks whether the distributor still knows the publication. If it does not, it cleans up at the
  publisher and publishes again. That takes 12 seconds, and the first copy another 20.
- `test_a_publication_that_the_distributor_has_forgotten_is_made_again` has the distributor forget everything in the
  same way and expects the website to be up to date afterwards.
- The page [replication-behind](../runbooks/replication-behind.md) begins with the agents: if there are none at all,
  this is the reason.
