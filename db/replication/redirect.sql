-- On the recovery server: whoever looks for the replica that the publication was made on is sent to the listener, so
-- the agents find the publisher again after a failover.
SET NOCOUNT ON;
USE distribution;

DECLARE @Publisher sysname, @Listener sysname;

-- Replication numbers the servers in a list of its own. The same number in sys.servers is another server.
SELECT TOP (1) @Publisher = S.srvname
FROM dbo.MSpublications AS P
INNER JOIN dbo.MSreplservers AS S ON S.srvid = P.publisher_id
WHERE P.publisher_db = N'service' AND P.publication = N'order_status';
IF @Publisher IS NULL
    THROW 57001, 'The distributor does not know the publication yet.', 1;

IF NOT EXISTS (SELECT 1 FROM dbo.MSredirected_publishers WHERE original_publisher = @Publisher AND publisher_db = N'service')
    EXEC sys.sp_redirect_publisher @original_publisher = @Publisher, @publisher_db = N'service', @redirected_publisher = N'$(LISTENER)';

-- Asks every replica whether it could be the publisher, and fails if one could not.
EXEC sys.sp_validate_replica_hosts_as_publishers
    @original_publisher = @Publisher, @publisher_db = N'service', @redirected_publisher = @Listener OUTPUT;
SELECT @Publisher AS Publisher, @Listener AS SentTo;
