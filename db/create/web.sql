-- What the website shows, on a server that the shops do not depend on. Replication fills it.
IF DB_ID(N'web') IS NULL
    CREATE DATABASE web
        ON PRIMARY (NAME = web, FILENAME = N'/sql/data/web.mdf', SIZE = 64MB, FILEGROWTH = 64MB)
        LOG ON (NAME = web_log, FILENAME = N'/sql/log/web.ldf', SIZE = 64MB, FILEGROWTH = 64MB);
GO
-- Everything in it comes again from the service centre's database, so there are no log backups.
ALTER DATABASE web SET RECOVERY SIMPLE;
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'web' AND is_read_committed_snapshot_on = 0)
    ALTER DATABASE web SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE;
GO
USE web;
IF USER_ID(N'replication') IS NULL
    CREATE USER [replication] FOR LOGIN [replication];
ALTER ROLE db_owner ADD MEMBER [replication];
-- Replication creates the tables, and again after every new snapshot, so rights on single tables would be lost.
IF USER_ID(N'monitoring') IS NULL
    CREATE USER monitoring FOR LOGIN monitoring;
ALTER ROLE db_datareader ADD MEMBER monitoring;
