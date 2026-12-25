-- What is in the backup store. The list comes from the store itself and the log sequence numbers from the backups'
-- own headers, so all of this can be built on an empty server that has never seen the ones that made the backups.
-- That is the case it is for.

-- The store itself: the name of the credential that this server has for it. cfg.Apply copies it here, because an
-- ordinary login cannot see credentials.
CREATE TABLE bak.Store
(
    OnlyRow       tinyint          NOT NULL CONSTRAINT PK_Store PRIMARY KEY CONSTRAINT CK_Store_OnlyRow CHECK (OnlyRow = 1),
    Url           nvarchar(200)    NOT NULL CONSTRAINT CK_Store_Url CHECK (Url LIKE N's3://%')
);

CREATE TABLE bak.StoredFile
(
    Url           nvarchar(400)    COLLATE Latin1_General_100_BIN2 NOT NULL CONSTRAINT PK_StoredFile PRIMARY KEY,
    SizeBytes     bigint           NOT NULL,
    -- From the file's name.
    DatabaseName  sysname          NOT NULL,
    BackupType    char(1)          NOT NULL,   -- D full, L log
    ServerName    sysname          NOT NULL,
    StartedAt     datetime2(3)     NOT NULL,
    -- From RESTORE HEADERONLY, which is only asked about files that a restore may need.
    FinishedAt    datetime2(0)     NULL,
    FirstLsn      numeric(25, 0)   NULL,
    LastLsn       numeric(25, 0)   NULL,
    -- A database gets a new fork when its history splits: it was restored in place, or a failover was forced. A log
    -- backup from the moment of the split begins on one fork and ends on the next.
    FirstForkId   uniqueidentifier NULL,
    ForkId        uniqueidentifier NULL,
    ForkPointLsn  numeric(25, 0)   NULL,       -- where the split is, if it is in this backup
    DataBytes     bigint           NULL,
    CompleteUntil datetime2(3)     NULL,       -- a log backup has everything that was committed before this
    ReadError     nvarchar(2048)   NULL,       -- why the header could not be read the last time
    CONSTRAINT CK_StoredFile_BackupType CHECK (BackupType IN ('D', 'L')),
    INDEX IX_StoredFile_ByTime (DatabaseName, BackupType, StartedAt)
);

-- The databases that a restore on this server may replace or drop. Nothing else that exists is ever touched.
CREATE TABLE bak.Copy
(
    CopyName      sysname          NOT NULL CONSTRAINT PK_Copy PRIMARY KEY,
    SourceName    sysname          NOT NULL,
    Purpose       varchar(8)       NOT NULL CONSTRAINT CK_Copy_Purpose CHECK (Purpose IN ('delayed', 'drill', 'manual')),
    MadeAt        datetime2(0)     NOT NULL CONSTRAINT DF_Copy_MadeAt DEFAULT SYSUTCDATETIME(),
    -- The moment that the copy shows.
    ReachedAt     datetime2(3)     NULL,
    -- While this is set a delayed copy waits there, for somebody who is looking for lost rows.
    HeldAt        datetime2(3)     NULL
);

-- Each restore drill: what was asked for and what came out.
CREATE TABLE bak.Drill
(
    DrillId       int IDENTITY     NOT NULL CONSTRAINT PK_Drill PRIMARY KEY,
    StartedAt     datetime2(3)     NOT NULL,
    DatabaseName  sysname          NOT NULL,
    AskedFor      datetime2(3)     NOT NULL,
    LastChangeAt  datetime2(3)     NULL,       -- the last transaction that is in the copy
    Files         int              NULL,
    DataBytes     bigint           NULL,
    RestoreMs     int              NULL,
    CheckMs       int              NULL,
    Error         nvarchar(2048)   NULL
);
