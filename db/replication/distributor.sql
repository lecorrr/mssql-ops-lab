-- On the recovery server: the database that keeps every change until the subscriber has it. It is not on one of the
-- replicas, so that the group and replication do not go down together.
SET NOCOUNT ON;
IF NOT EXISTS (SELECT 1 FROM sys.servers WHERE is_distributor = 1)
    EXEC sys.sp_adddistributor @distributor = @@SERVERNAME, @password = N'$(DISTRIBUTOR_PASSWORD)';
IF DB_ID(N'distribution') IS NULL
    EXEC sys.sp_adddistributiondb
        @database = N'distribution', @data_folder = N'/sql/data', @log_folder = N'/sql/log', @security_mode = 1,
        @min_distretention = 0, @max_distretention = 72;    -- hours; a subscriber that is away longer starts again
GO
USE distribution;
-- The passwords of the agents are kept encrypted with this.
IF NOT EXISTS (SELECT 1 FROM sys.symmetric_keys WHERE name = N'##MS_DatabaseMasterKey##')
    CREATE MASTER KEY ENCRYPTION BY PASSWORD = N'$(MASTER_KEY)';
IF USER_ID(N'replication') IS NULL
    CREATE USER [replication] FOR LOGIN [replication];
ALTER ROLE db_owner ADD MEMBER [replication];
