-- Run on every replica, the primary included.
SET NOCOUNT ON;

IF NOT EXISTS (SELECT 1 FROM sys.availability_groups WHERE name = N'$(GROUP_NAME)')
BEGIN
    ALTER AVAILABILITY GROUP $(GROUP_NAME) JOIN WITH (CLUSTER_TYPE = EXTERNAL);
    PRINT N'changed: joined the group';
END;
GO
-- Automatic seeding creates the databases here, and it needs to be allowed to.
ALTER AVAILABILITY GROUP $(GROUP_NAME) GRANT CREATE ANY DATABASE;
-- What the cluster's agent needs to promote and demote this replica, and no more.
GRANT ALTER, CONTROL, VIEW DEFINITION ON AVAILABILITY GROUP::$(GROUP_NAME) TO cluster_agent;
