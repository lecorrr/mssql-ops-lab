# 12 The replication that only looked fine

Twice, replication was checked and found to be fine, and twice it **was not**.

## The wrong server

After a failover the agents have to find the new primary. For that, the distributor gets a redirection: whoever looks
for the server that has published goes to the listener instead. The script had looked up that server's name by its
number, and taken the number from the wrong list. `distribution` has a list of servers of its own (`MSreplservers`), and
number 2 there is another server than number 2 in `sys.servers`.

The redirection was registered without an error, for a server that had never published. Everything worked. It would have
stopped working at the first failover.

## The copy that was equal

After a rebuild the check compared the rows at both ends and found no difference. But the agent that makes the first
copy had refused to work (error 54057, "the publisher is inactive"). The rows were equal because they were the old ones
and nobody had changed an order meanwhile.

## Why

Both checks asked whether something *was configured* or *is the same*. Neither asked whether a change arrives.

## What has changed

- Before the lab says that replication works, it sends a heartbeat and waits until it comes out at the other end.
- `test_the_agents_are_sent_to_the_listener_from_the_server_that_published` checks the redirection against the list that
  replication itself uses, and `sp_validate_replica_hosts_as_publishers` asks every replica whether it could publish.
- Every drill ends with the same heartbeat.
