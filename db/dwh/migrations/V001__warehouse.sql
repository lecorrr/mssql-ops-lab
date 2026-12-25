-- Sales by day, shop and item. A package of Integration Services copies what has changed into stage, and one procedure
-- puts it into its place in one transaction, so a load that breaks in the middle has changed nothing.
CREATE SCHEMA stage;
GO
CREATE SCHEMA dim;
GO
CREATE SCHEMA fact;
GO
CREATE SCHEMA etl;
GO
-- Every run of a package. The last one that succeeded also says where the next one goes on.
CREATE TABLE etl.Run
(
    RunId        int IDENTITY   NOT NULL CONSTRAINT PK_Run PRIMARY KEY,
    Package      varchar(30)    NOT NULL,
    FileName     nvarchar(260)  NULL,       -- for a package that reads a file
    StartedAt    datetime2(3)   NOT NULL CONSTRAINT DF_Run_StartedAt DEFAULT SYSUTCDATETIME(),
    FinishedAt   datetime2(3)   NULL,
    Outcome      varchar(10)    NOT NULL CONSTRAINT DF_Run_Outcome DEFAULT 'running',
    FromVersion  bigint         NULL,       -- the source's rowversion: from this one,
    UpToVersion  bigint         NULL,       -- up to but without this one
    SourceFork   uniqueidentifier NULL,     -- in this history of the source. See etl.FindStart
    RowsRead     bigint         NULL,
    RowsWritten  bigint         NULL,
    RowsRejected bigint         NULL,
    Error        nvarchar(2048) NULL,
    CONSTRAINT CK_Run_Outcome CHECK (Outcome IN ('running', 'succeeded', 'failed')),
    INDEX IX_Run_LastOfPackage (Package, Outcome, RunId) INCLUDE (UpToVersion, FinishedAt)
);

CREATE TABLE etl.RejectedRow
(
    RejectedRowId int IDENTITY   NOT NULL CONSTRAINT PK_RejectedRow PRIMARY KEY,
    RunId         int            NOT NULL CONSTRAINT FK_RejectedRow_Run REFERENCES etl.Run (RunId),
    Reason        nvarchar(200)  NOT NULL,
    Line          nvarchar(max)  NOT NULL,
    INDEX IX_RejectedRow_Run (RunId)
);

-- Dimensions. The Ref is the UUID that the trade system knows a thing by; the Key is short and belongs to the warehouse.
-- A name is NULL for something that a sale mentioned before the dimensions were loaded. The next load fills it in.
CREATE TABLE dim.Item
(
    ItemKey     int IDENTITY   NOT NULL CONSTRAINT PK_Item PRIMARY KEY,
    ItemRef     binary(16)     NOT NULL CONSTRAINT UQ_Item_Ref UNIQUE,
    Code        nvarchar(11)   NULL,
    Name        nvarchar(100)  NULL,
    Article     nvarchar(25)   NULL,
    IsDeleted   bit            NOT NULL CONSTRAINT DF_Item_IsDeleted DEFAULT 0,
    INDEX IX_Item_Article (Article)
);
CREATE TABLE dim.Shop
(
    ShopKey     int IDENTITY   NOT NULL CONSTRAINT PK_Shop PRIMARY KEY,
    ShopRef     binary(16)     NOT NULL CONSTRAINT UQ_Shop_Ref UNIQUE,
    Code        nvarchar(11)   NULL,
    Name        nvarchar(100)  NULL,
    IsDeleted   bit            NOT NULL CONSTRAINT DF_Shop_IsDeleted DEFAULT 0
);
-- No tax numbers: no report asks for them, and what is not here cannot leak from here.
CREATE TABLE dim.Customer
(
    CustomerKey int IDENTITY   NOT NULL CONSTRAINT PK_Customer PRIMARY KEY,
    CustomerRef binary(16)     NOT NULL CONSTRAINT UQ_Customer_Ref UNIQUE,
    Code        nvarchar(11)   NULL,
    Name        nvarchar(100)  NULL,
    IsDeleted   bit            NOT NULL CONSTRAINT DF_Customer_IsDeleted DEFAULT 0
);

-- One partition for each month. etl.EnsurePartitions makes them before they are needed.
CREATE PARTITION FUNCTION ByMonth (date) AS RANGE RIGHT FOR VALUES ();
CREATE PARTITION SCHEME ByMonth AS PARTITION ByMonth ALL TO ([PRIMARY]);
GO
CREATE TABLE fact.Sale
(
    SoldOn      date           NOT NULL,
    SoldAt      datetime2(0)   NOT NULL,
    ShopKey     int            NOT NULL,
    ItemKey     int            NOT NULL,
    CustomerKey int            NOT NULL,
    Quantity    numeric(15, 3) NOT NULL,
    Amount      numeric(15, 2) NOT NULL,
    DocumentRef binary(16)     NOT NULL,
    LineNumber  int            NOT NULL
) ON ByMonth (SoldOn);
-- Reports read a few columns of very many rows, which is what a columnstore is for.
CREATE CLUSTERED COLUMNSTORE INDEX CCI_Sale ON fact.Sale ON ByMonth (SoldOn);
-- And a load looks for the lines of single documents, which it is not for.
CREATE UNIQUE INDEX UQ_Sale_DocumentLine ON fact.Sale (DocumentRef, LineNumber, SoldOn) ON ByMonth (SoldOn);

CREATE TABLE fact.SupplierPrice
(
    ItemKey     int            NOT NULL,
    ValidFrom   date           NOT NULL,
    Price       numeric(15, 2) NOT NULL,
    RunId       int            NOT NULL CONSTRAINT FK_SupplierPrice_Run REFERENCES etl.Run (RunId),
    CONSTRAINT PK_SupplierPrice PRIMARY KEY (ItemKey, ValidFrom),
    CONSTRAINT CK_SupplierPrice_Price CHECK (Price > 0),
    INDEX IX_SupplierPrice_Run (RunId)          -- what one list has changed
);

-- Staging: emptied before every load, and without keys, because what comes in is only checked afterwards.
CREATE TABLE stage.Item (
    Ref binary(16) NOT NULL, Code nvarchar(11) NOT NULL, Name nvarchar(100) NOT NULL, Article nvarchar(25) NOT NULL, IsDeleted bit NOT NULL
);
CREATE TABLE stage.Shop (Ref binary(16) NOT NULL, Code nvarchar(11) NOT NULL, Name nvarchar(100) NOT NULL, IsDeleted bit NOT NULL);
CREATE TABLE stage.Customer (Ref binary(16) NOT NULL, Code nvarchar(11) NOT NULL, Name nvarchar(100) NOT NULL, IsDeleted bit NOT NULL);
CREATE TABLE stage.Sale
(
    DocumentRef binary(16)     NOT NULL,
    IsPosted    bit            NOT NULL,        -- 0: cancelled, its lines have to go
    SoldAt      datetime2(0)   NOT NULL,
    ShopRef     binary(16)     NOT NULL,
    CustomerRef binary(16)     NOT NULL,
    LineNumber  int            NULL,            -- NULL: a document without lines
    ItemRef     binary(16)     NULL,
    Quantity    numeric(15, 3) NULL,
    Amount      numeric(15, 2) NULL
);
CREATE TABLE stage.SupplierPrice (Article nvarchar(25) NULL, Name nvarchar(200) NULL, Price numeric(15, 2) NULL, ValidFrom date NULL);
-- The line as it is in the file, which is Windows-1251 like this database.
CREATE TABLE stage.RejectedLine (Line varchar(max) NULL, ErrorCode int NULL, ErrorColumn int NULL);
