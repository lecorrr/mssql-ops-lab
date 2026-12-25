-- The trade system's database. Created on the primary; the group brings it to the others.
IF DB_ID(N'trade') IS NULL
BEGIN
    CREATE DATABASE trade
        ON PRIMARY (NAME = trade, FILENAME = N'/sql/data/trade.mdf', SIZE = 256MB, FILEGROWTH = 128MB)
        LOG ON (NAME = trade_log, FILENAME = N'/sql/log/trade.ldf', SIZE = 256MB, FILEGROWTH = 128MB);
    -- Until its history is complete. Nothing has to survive a crash before that, and a load that broke off can be told
    -- from a database that people work with. The last step of the load sets it to full (src/opslab/history.py).
    ALTER DATABASE trade SET RECOVERY SIMPLE;
END;
GO
-- Readers see the last committed version of a row instead of waiting for whoever is changing it.
IF EXISTS (SELECT 1 FROM sys.databases WHERE name = N'trade' AND is_read_committed_snapshot_on = 0)
    ALTER DATABASE trade SET READ_COMMITTED_SNAPSHOT ON WITH ROLLBACK IMMEDIATE;
