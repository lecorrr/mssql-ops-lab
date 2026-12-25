-- The toolbox. On every server, and in simple recovery: its log is not worth a chain of backups.
IF DB_ID(N'dba') IS NULL
    CREATE DATABASE dba
        ON PRIMARY (NAME = dba, FILENAME = N'/sql/data/dba.mdf', SIZE = 128MB, FILEGROWTH = 64MB)
        LOG ON (NAME = dba_log, FILENAME = N'/sql/log/dba.ldf', SIZE = 64MB, FILEGROWTH = 64MB);
GO
ALTER AUTHORIZATION ON DATABASE::dba TO sa;
ALTER DATABASE dba SET RECOVERY SIMPLE;
