-- On the primary: what goes to the website is the number of an order and how far it is, and the heartbeat. Names and
-- telephone numbers of the customers stay where they are.
--
-- The trade system's database is not published, and should not be. Its platform rebuilds a table by making a new one
-- and dropping the old, and SQL Server does not let anybody drop a table that is published.
SET NOCOUNT ON;
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'service' AND is_published = 0)
    EXEC sys.sp_replicationdboption @dbname = N'service', @optname = N'publish', @value = N'true';
GO
USE service;
IF EXISTS (SELECT 1 FROM dbo.syspublications WHERE name = N'order_status')
    RETURN;

EXEC sys.sp_addlogreader_agent
    @publisher_security_mode = 0, @publisher_login = N'replication', @publisher_password = N'$(REPLICATION_PASSWORD)';
EXEC sys.sp_addpublication
    @publication = N'order_status', @repl_freq = N'continuous', @status = N'active', @independent_agent = N'true',
    @sync_method = N'concurrent', @retention = 0, @allow_push = N'true', @immediate_sync = N'false',
    @allow_anonymous = N'false', @replicate_ddl = 1;
-- Only when it is asked for (1). By default this agent looks every five minutes whether somebody needs a snapshot, and
-- if it does so in the moment when it is started below, that is an error.
EXEC sys.sp_addpublication_snapshot
    @publication = N'order_status', @frequency_type = 1, @publisher_security_mode = 0, @publisher_login = N'replication',
    @publisher_password = N'$(REPLICATION_PASSWORD)';
EXEC sys.sp_addarticle
    @publication = N'order_status', @article = N'OrderStatus', @source_owner = N'web', @source_object = N'OrderStatus',
    @type = N'logbased', @schema_option = 0x000000000803509F, @identityrangemanagementoption = N'manual',
    @destination_table = N'OrderStatus', @destination_owner = N'dbo';
EXEC sys.sp_addarticle
    @publication = N'order_status', @article = N'Heartbeat', @source_owner = N'web', @source_object = N'Heartbeat',
    @type = N'logbased', @schema_option = 0x000000000803509F, @identityrangemanagementoption = N'manual',
    @destination_table = N'Heartbeat', @destination_owner = N'dbo';
EXEC sys.sp_addsubscription
    @publication = N'order_status', @subscriber = N'$(SUBSCRIBER)', @destination_db = N'web', @subscription_type = N'Push',
    @sync_type = N'automatic', @article = N'all', @update_mode = N'read only';
EXEC sys.sp_addpushsubscription_agent
    @publication = N'order_status', @subscriber = N'$(SUBSCRIBER)', @subscriber_db = N'web', @subscriber_security_mode = 0,
    @subscriber_login = N'replication', @subscriber_password = N'$(REPLICATION_PASSWORD)';
EXEC sys.sp_startpublication_snapshot @publication = N'order_status';
