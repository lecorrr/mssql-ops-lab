-- On the recovery server, once for each replica: any of them can be the one that publishes.
IF NOT EXISTS (SELECT 1 FROM msdb.dbo.MSdistpublishers WHERE name = N'$(REPLICA)')
    EXEC sys.sp_adddistpublisher
        @publisher = N'$(REPLICA)', @distribution_db = N'distribution', @security_mode = 0, @login = N'replication',
        @password = N'$(REPLICATION_PASSWORD)', @working_directory = N'/var/opt/mssql/repldata', @publisher_type = N'MSSQLSERVER';
-- A replica becomes active when it introduces itself with sp_adddistributor. One that did so long ago, before the
-- distribution database was made anew, does not do it again, and no snapshot is taken of a publisher that is not active.
IF EXISTS (SELECT 1 FROM msdb.dbo.MSdistpublishers WHERE name = N'$(REPLICA)' AND active = 0)
    EXEC sys.sp_changedistpublisher @publisher = N'$(REPLICA)', @property = N'active', @value = N'true';
