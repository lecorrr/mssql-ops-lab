-- The warehouse. It is not in the group: it can be loaded again, and its large queries should not disturb the shops.
IF DB_ID(N'dwh') IS NULL
    CREATE DATABASE dwh
        ON PRIMARY (NAME = dwh, FILENAME = N'/sql/data/dwh.mdf', SIZE = 256MB, FILEGROWTH = 256MB)
        LOG ON (NAME = dwh_log, FILENAME = N'/sql/log/dwh.ldf', SIZE = 256MB, FILEGROWTH = 256MB);
GO
ALTER DATABASE dwh SET RECOVERY SIMPLE;
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'dwh' AND is_read_committed_snapshot_on = 0)
    ALTER DATABASE dwh SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE;
