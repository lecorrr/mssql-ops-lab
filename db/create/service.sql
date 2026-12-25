-- The service centre's database. Created on the primary; the group brings it to the others.
IF DB_ID(N'service') IS NULL
    CREATE DATABASE service
        ON PRIMARY (NAME = service, FILENAME = N'/sql/data/service.mdf', SIZE = 128MB, FILEGROWTH = 64MB)
        LOG ON (NAME = service_log, FILENAME = N'/sql/log/service.ldf', SIZE = 64MB, FILEGROWTH = 64MB);
GO
ALTER DATABASE service SET RECOVERY FULL;
-- Readers see the last committed version of a row instead of waiting for whoever is changing it.
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'service' AND is_read_committed_snapshot_on = 0)
    ALTER DATABASE service SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE;
