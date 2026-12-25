-- On every replica: where the distributor is, and who subscribes. A replica that does not know both cannot take over.
SET NOCOUNT ON;
IF NOT EXISTS (SELECT 1 FROM sys.servers WHERE is_distributor = 1)
    EXEC sys.sp_adddistributor @distributor = N'$(DISTRIBUTOR)', @password = N'$(DISTRIBUTOR_PASSWORD)';
IF NOT EXISTS (SELECT 1 FROM sys.servers WHERE name = N'$(SUBSCRIBER)')
    EXEC sys.sp_addlinkedserver @server = N'$(SUBSCRIBER)';
