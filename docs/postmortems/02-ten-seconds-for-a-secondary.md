# 02 Ten seconds for a secondary

SQL Server was updated on a secondary, a server that nobody sells on. **No shop could sell for ten to twelve seconds**,
and the same happened with every other secondary.

## What happened

The drill `rolling-update` puts another build on all servers, and then the first one again, while cashiers sell. The
plan had two pauses, one for each time that the primary moves. The cashiers counted eight. Six of them were secondaries
that had been taken out of the cluster in good order. Both rounds together cost 143 seconds, and about half of that was
for servers on which nobody works.

## Why

A primary waits for *every* secondary that is synchronized, and not only for the one copy that it needs. If one of them
goes away without a word, the primary waits until it has heard nothing for ten seconds (`SESSION_TIMEOUT`). Only then
does it go on with the other one, and until then nobody can commit anything.

Taking a server out of the cluster (`pcs node standby`) is going away without a word. The cluster stops the replica, and
nobody tells the primary.

## How it was noticed

By the cashiers. Every server for itself looked fine, and the update said that everything had gone well.

## What has changed

- `opslab patch` suspends the databases of a secondary first (`ALTER DATABASE … SET HADR SUSPEND`). Then the primary
  knows at once that it does not have to wait. At the end they are resumed.
- `opslab replace …` does the same now, if the server still answers. That was found much later, by asking who else takes
  a server away without a word. A secondary that worked was replaced while people were selling, and the longest pause
  was 12.5 seconds. Now it is 1.1: `test_the_primary_is_told_before_a_server_goes_away_on_purpose`.
- What is left of an update is the two moves of the primary, 24 and 25 seconds. At first they took 35 and 37. The update
  had asked for the move as soon as SQL Server had everything again, while the cluster was still taking the last server
  back. A cluster does all that is waiting in one go: the old primary stopped at once, and everybody waited for the
  rest. Now the update asks when the cluster has nothing left to do (`crm_resource --wait`).
- The drill fails if there is one pause of more than five seconds too many.
- The page [update-sql-server](../runbooks/update-sql-server.md) says it for those who do it by hand.
- A secondary that *dies* cannot say goodbye. That still costs about twelve seconds, see the drill `new-server` in [high
  availability](../high-availability.md#what-has-been-tried). It is the price for never losing a confirmed sale. The
  time could be cut to five seconds, and Microsoft advises to stay at ten or more.
