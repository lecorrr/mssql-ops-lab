-- The log of everything that runs by itself, and the plan of what is to run. Every server has this database for
-- itself. It is not in the availability group, because what it says is about one server.
CREATE SCHEMA ops;
GO
CREATE SCHEMA cfg;
GO
CREATE SCHEMA bak;
GO
CREATE SCHEMA maint;
GO
CREATE SCHEMA mon;
GO
CREATE SCHEMA perf;
GO
CREATE SCHEMA sec;
GO
CREATE SCHEMA onec;
GO
CREATE TABLE ops.Run
(
    RunId        bigint IDENTITY  NOT NULL CONSTRAINT PK_Run PRIMARY KEY,
    Task         nvarchar(60)     NOT NULL,
    DatabaseName sysname          NULL,     -- NULL: the task is not about one database
    StartedAt    datetime2(3)     NOT NULL CONSTRAINT DF_Run_StartedAt DEFAULT SYSUTCDATETIME(),
    FinishedAt   datetime2(3)     NULL,     -- NULL: still running, or the server went down meanwhile
    Outcome      varchar(10)      NOT NULL CONSTRAINT DF_Run_Outcome DEFAULT 'running',
    Detail       nvarchar(2048)   NULL,     -- what was done, or the error
    CONSTRAINT CK_Run_Outcome CHECK (Outcome IN ('running', 'succeeded', 'failed')),
    CONSTRAINT CK_Run_FinishedWhenItHasAnOutcome CHECK ((Outcome = 'running' AND FinishedAt IS NULL)
        OR (Outcome <> 'running' AND FinishedAt IS NOT NULL)),
    INDEX IX_Run_LastOfTask (Task, DatabaseName, StartedAt) INCLUDE (Outcome, FinishedAt)
);

-- The databases that are looked after, and how. Everything else on a server is a system database or a copy.
CREATE TABLE bak.Policy
(
    DatabaseName sysname      NOT NULL CONSTRAINT PK_Policy PRIMARY KEY,
    LogEveryMin  smallint     NULL,         -- NULL: simple recovery, no log backups
    FullEveryH   smallint     NOT NULL,
    DelayMin     smallint     NULL,         -- how far the delayed copy stays behind; NULL: there is none
    OneEach      bit          NOT NULL,     -- 1: every server has its own, and each of them is backed up
    Reason       nvarchar(400) NOT NULL,
    CONSTRAINT CK_Policy_LogEveryMin CHECK (LogEveryMin BETWEEN 1 AND 1440),
    CONSTRAINT CK_Policy_FullEveryH CHECK (FullEveryH BETWEEN 1 AND 744),
    CONSTRAINT CK_Policy_DelayMin CHECK (DelayMin BETWEEN 0 AND 10080)
);

INSERT INTO bak.Policy (DatabaseName, LogEveryMin, FullEveryH, DelayMin, OneEach, Reason)
VALUES
    (N'trade', 5, 24, 30, 0,
        N'The company stands still without it. Five minutes of sales can be typed in again from the receipts, a day cannot.'),
    (N'service', 5, 24, 30, 0, N'Orders of the service centre. It is in the same group and has the same promise.'),
    (N'dwh', NULL, 168, NULL, 0, N'Can be loaded again from trade. The backup only saves the time that takes.'),
    (N'dba', NULL, 24, NULL, 1, N'The history of the runs and the settings of this server.'),
    (N'master', NULL, 24, NULL, 1, N'Logins and settings, for the day when the server has to be built again.'),
    (N'msdb', NULL, 24, NULL, 1, N'Jobs and their history.');

-- SQL Server Agent's jobs. ops.EnsureJobs makes the Agent agree with this table.
CREATE TABLE ops.Job
(
    JobName      sysname        NOT NULL CONSTRAINT PK_Job PRIMARY KEY,
    Command      nvarchar(max)  NOT NULL,
    RunsOn       varchar(8)     NOT NULL,
    EveryMin     smallint       NULL,       -- either this
    DailyAt      time(0)        NULL,       -- or this, in UTC,
    WeekDay      tinyint        NULL,       -- and with this only once a week: 1 Sunday to 7 Saturday
    Reason       nvarchar(400)  NOT NULL,
    CONSTRAINT CK_Job_RunsOn CHECK (RunsOn IN ('all', 'replica', 'recovery')),
    CONSTRAINT CK_Job_OneKindOfSchedule CHECK ((EveryMin IS NULL AND DailyAt IS NOT NULL)
        OR (EveryMin BETWEEN 1 AND 1439 AND DailyAt IS NULL AND WeekDay IS NULL)),
    CONSTRAINT CK_Job_WeekDay CHECK (WeekDay BETWEEN 1 AND 7)
);

INSERT INTO ops.Job (JobName, Command, RunsOn, EveryMin, DailyAt, WeekDay, Reason)
VALUES
    (N'dba - log backups', N'EXEC bak.BackupDatabases @Type = ''LOG'';', 'all', 1, NULL, NULL,
        N'Asks every minute whether one is due, on every server. So one that failed during a failover is made a minute later.'),
    (N'dba - full backups', N'EXEC bak.BackupDatabases @Type = ''FULL'';', 'all', NULL, '23:12', NULL,
        N'After the shops have closed.'),
    (N'dba - statistics', N'EXEC maint.UpdateStatistics;', 'all', NULL, '00:40', NULL,
        N'Before the morning''s first queries. Does something on the primary only.'),
    (N'dba - indexes', N'EXEC maint.RebuildIndexes;', 'all', NULL, '01:20', 1,
        N'Once a week. Can be stopped at any moment and goes on where it was.'),
    (N'dba - old months of the warehouse',
        N'IF DB_ID(N''dwh'') IS NOT NULL EXEC (N''EXEC dwh.etl.CompressOldMonths;'');', 'recovery', NULL, '02:10', 1,
        N'Sales arrive in small portions, and what arrives like that is only compressed later.'),
    (N'dba - integrity', N'EXEC maint.CheckDatabases;', 'all', NULL, '03:05', 1,
        N'On every replica, because each has its own disks and a damaged page is not replicated.'),
    (N'dba - users without a login', N'EXEC sec.CheckUsers;', 'all', NULL, '06:10', NULL,
        N'Logins are not replicated. A missing one is only noticed after a failover, when nobody gets in.'),
    (N'dba - performance snapshot', N'EXEC perf.TakeSnapshot;', 'all', 1, NULL, NULL,
        N'SQL Server counts waits since its start. What happened at 14:05 can only be told from two snapshots.'),
    (N'dba - heartbeat',
        N'IF sys.fn_hadr_is_primary_replica(N''service'') = 1
            EXEC (N''UPDATE service.web.Heartbeat SET BeatAt = SYSUTCDATETIME();'');', 'replica', 1, NULL, NULL,
        N'Replication carries the row to the website''s server. There its age says how far replication is behind.'),
    (N'dba - backup chain', N'EXEC bak.CheckChains;', 'recovery', 5, NULL, NULL,
        N'A log backup that somebody took by hand leaves a hole, and nothing after it can be restored.'),
    (N'dba - delayed copies', N'EXEC bak.RollDelayedCopies;', 'recovery', 5, NULL, NULL,
        N'Keeps a copy half an hour behind, for the UPDATE without a WHERE.'),
    (N'dba - restore drill', N'EXEC bak.RestoreDrill;', 'recovery', NULL, '04:15', 7,
        N'A backup is worth what its last restore proved.'),
    (N'dba - tidy up', N'EXEC ops.PurgeHistory;', 'all', NULL, '22:20', NULL,
        N'Logs that nobody shortens fill the disk one day.');
