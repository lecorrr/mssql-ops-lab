-- How a server is meant to be set up, each value with its reason. cfg.Drift compares this with what the server does,
-- and cfg.Apply makes them the same. ServerName is NULL for a value that holds everywhere.
CREATE TABLE cfg.InstanceSetting
(
    SettingId    int IDENTITY   NOT NULL CONSTRAINT PK_InstanceSetting PRIMARY KEY,
    Name         nvarchar(35)   NOT NULL,       -- as in sys.configurations
    ServerName   sysname        NULL,
    Value        int            NOT NULL,
    Reason       nvarchar(400)  NOT NULL,
    CONSTRAINT UQ_InstanceSetting_OnePerServer UNIQUE (Name, ServerName)
);

INSERT INTO cfg.InstanceSetting (Name, ServerName, Value, Reason)
VALUES
    (N'show advanced options', NULL, 1, N'Most of the others are hidden without it.'),
    (N'max server memory (MB)', NULL, 1408,
        N'mssql.conf gives the process 2048. The rest of that is for threads, backups, certificates and the group''s own work.'),
    (N'max server memory (MB)', N'sql4', 1280, N'Integration Services runs beside it.'),
    (N'max degree of parallelism', NULL, 1,
        N'Many short transactions of a 1C system. One query on all cores makes everybody wait, and 1C recommends 1.'),
    (N'max degree of parallelism', N'sql4', 2, N'Few and large queries over the warehouse.'),
    (N'cost threshold for parallelism', NULL, 50, N'The default of 5 was right for the computers of the nineties.'),
    (N'optimize for ad hoc workloads', NULL, 1, N'A statement that is seen once leaves a note in memory and not a whole plan.'),
    (N'backup compression default', NULL, 1, N'Less to write, less to send.'),
    (N'backup checksum default', NULL, 1, N'A damaged page stops the backup. Otherwise it would be in every backup from then on.'),
    (N'remote admin connections', NULL, 1,
        N'The one connection that still works when the server has no threads left, also from another computer.'),
    (N'blocked process threshold (s)', NULL, 5, N'Whoever waits for a lock longer than this is written down, with the one who holds it.'),
    (N'xp_cmdshell', NULL, 0, N'Would let SQL run commands on the server.'),
    (N'Ole Automation Procedures', NULL, 0, N'The same through another door.');

-- What every database that is in bak.Policy has to be like, but not the system ones.
CREATE TABLE cfg.DatabaseSetting
(
    Name         nvarchar(40)   NOT NULL CONSTRAINT PK_DatabaseSetting PRIMARY KEY,
    Expected     nvarchar(60)   NOT NULL,
    Correction   nvarchar(200)  NULL,           -- what comes after ALTER DATABASE x; NULL: look into it by hand
    Reason       nvarchar(400)  NOT NULL
);

INSERT INTO cfg.DatabaseSetting (Name, Expected, Correction, Reason)
VALUES
    (N'page_verify_option_desc', N'CHECKSUM', N'SET PAGE_VERIFY CHECKSUM',
        N'The only way to notice that a disk gave back something else than was written.'),
    (N'is_auto_shrink_on', N'0', N'SET AUTO_SHRINK OFF', N'Shrinks, tears the indexes apart, and grows again.'),
    (N'is_auto_close_on', N'0', N'SET AUTO_CLOSE OFF', N'Empties the memory whenever the last user leaves.'),
    (N'is_auto_create_stats_on', N'1', N'SET AUTO_CREATE_STATISTICS ON', N'Without them the optimizer guesses.'),
    (N'is_auto_update_stats_on', N'1', N'SET AUTO_UPDATE_STATISTICS ON', N'The nightly job does the rest.'),
    (N'is_trustworthy_on', N'0', N'SET TRUSTWORTHY OFF', N'Lets an owner of the database become an administrator of the server.'),
    (N'is_query_store_on', N'1', N'SET QUERY_STORE = ON (OPERATION_MODE = READ_WRITE)',
        N'Keeps the plans of yesterday, to compare with the plans of today.'),
    (N'compatibility_level', N'160', NULL,
        N'A database that came from an older server keeps its old optimizer. Raise it on purpose, with the Query Store watching.'),
    (N'owner', N'sa', N'', N'A database that belongs to a person breaks when the person leaves.');

-- What was made on the server itself, outside of this database, and from which text. SQL Server does not keep the text
-- of an event session or an audit, so this is how a changed definition is noticed.
CREATE TABLE cfg.Installed
(
    Name         sysname        NOT NULL CONSTRAINT PK_Installed PRIMARY KEY,
    Definition   binary(32)     NOT NULL,       -- SHA-256 of the text
    InstalledAt  datetime2(0)   NOT NULL CONSTRAINT DF_Installed_InstalledAt DEFAULT SYSUTCDATETIME()
);

-- What the Agent and this database keep.
CREATE TABLE cfg.Retention
(
    Name         nvarchar(40)   NOT NULL CONSTRAINT PK_Retention PRIMARY KEY,
    Days         smallint       NOT NULL CONSTRAINT CK_Retention_Days CHECK (Days BETWEEN 1 AND 3650)
);

INSERT INTO cfg.Retention (Name, Days)
VALUES (N'runs', 90), (N'performance', 14), (N'backup history', 90), (N'job history', 30);
