-- The trade system is a 1C:Enterprise configuration. There is no 1C server in this lab, so this file does what the
-- platform would do: it creates the tables, named and shaped by the platform's conventions. src/opslab/onec.py says
-- what each number stands for, and `make explain` shows the tables with their real names.
--
-- What to know about such a database:
--   * Every date is 2000 years ahead. The number is in _YearOffset.
--   * There are no foreign keys. The platform keeps the rules, and SQL Server does not know them.
--   * _Fld71RRef is a link to a row of another table. Which table is only written in the configuration.
--   * Nothing here is changed by hand. The platform rebuilds a table from its own description and drops what it does
--     not know. A new index is a property of a field in the configuration.
CREATE TABLE dbo._YearOffset (Ofset int NOT NULL);
INSERT INTO dbo._YearOffset (Ofset) VALUES (2000);

-- What belongs to what: DBNames, the list of all numbers. Compressed.
CREATE TABLE dbo.Params
(
    FileName    nvarchar(128)  NOT NULL,
    Creation    datetime2(0)   NOT NULL,
    Modified    datetime2(0)   NOT NULL,
    Attributes  smallint       NOT NULL,
    DataSize    bigint         NOT NULL,
    BinaryData  varbinary(max) NOT NULL,
    PartNo      int            NOT NULL,
    INDEX Params_ByFileName UNIQUE CLUSTERED (FileName, PartNo)
);

-- The configuration itself, a file for each object under the object's own UUID. Compressed too.
CREATE TABLE dbo.Config
(
    FileName    nvarchar(128)  NOT NULL,
    Creation    datetime2(0)   NOT NULL,
    Modified    datetime2(0)   NOT NULL,
    Attributes  smallint       NOT NULL,
    DataSize    bigint         NOT NULL,
    BinaryData  varbinary(max) NOT NULL,
    PartNo      int            NOT NULL,
    INDEX Config_ByFileName UNIQUE CLUSTERED (FileName, PartNo)
);
GO
-- Catalogues: items, counterparties, and the places where goods are.
CREATE TABLE dbo._Reference10
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,       -- for deletion
    _ParentIDRRef binary(16)    NOT NULL,       -- the folder it is in
    _Folder       binary(1)     NOT NULL,       -- 0x00 for a folder, 0x01 for an item
    _Code         nchar(11)     NOT NULL,
    _Description  nvarchar(100) NOT NULL,
    _Fld11        nvarchar(25)  NOT NULL,
    INDEX _Reference10_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Reference10_ByCode_SR (_Code, _IDRRef),
    INDEX _Reference10_ByDescr_SR (_Description, _IDRRef),
    INDEX _Reference10_ByParentCode_RSR (_ParentIDRRef, _Code, _IDRRef),
    INDEX _Reference10_ByField11_SR (_Fld11, _IDRRef)
);

CREATE TABLE dbo._Reference20
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,
    _Code         nchar(11)     NOT NULL,
    _Description  nvarchar(100) NOT NULL,
    _Fld21        nvarchar(12)  NOT NULL,
    INDEX _Reference20_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Reference20_ByCode_SR (_Code, _IDRRef),
    INDEX _Reference20_ByDescr_SR (_Description, _IDRRef)
);

CREATE TABLE dbo._Reference25
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,
    _Code         nchar(11)     NOT NULL,
    _Description  nvarchar(100) NOT NULL,
    _Fld26RRef    binary(16)    NOT NULL,
    INDEX _Reference25_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Reference25_ByCode_SR (_Code, _IDRRef)
);

CREATE TABLE dbo._Enum27
(
    _IDRRef       binary(16)    NOT NULL,
    _EnumOrder    numeric(10, 0) NOT NULL,
    INDEX _Enum27_ByKey UNIQUE CLUSTERED (_IDRRef)
);
GO
-- Documents, each with its lines: a sale, goods that came from a supplier, goods sent from one place to another.
CREATE TABLE dbo._Document40
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,
    _Date_Time    datetime2(0)  NOT NULL,
    _NumberPrefix datetime2(0)  NOT NULL,       -- numbers begin again at this date
    _Number       nchar(11)     NOT NULL,
    _Posted       binary(1)     NOT NULL,       -- 0x01: its movements are in the registers
    _Fld41RRef    binary(16)    NOT NULL,
    _Fld42RRef    binary(16)    NOT NULL,
    _Fld43        numeric(15, 2) NOT NULL,
    INDEX _Document40_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Document40_ByDocDate_TR (_Date_Time, _IDRRef),
    INDEX _Document40_ByDocNum_STR (_NumberPrefix, _Number, _IDRRef),
    INDEX _Document40_ByField42_RTR (_Fld42RRef, _Date_Time, _IDRRef)
);

CREATE TABLE dbo._Document40_VT44
(
    _Document40_IDRRef binary(16) NOT NULL,
    _KeyField     binary(4)     NOT NULL,
    _LineNo45     numeric(5, 0) NOT NULL,
    _Fld46RRef    binary(16)    NOT NULL,
    _Fld47        numeric(15, 3) NOT NULL,
    _Fld48        numeric(15, 2) NOT NULL,
    _Fld49        numeric(15, 2) NOT NULL,
    INDEX _Document40_VT44_ByKey UNIQUE CLUSTERED (_Document40_IDRRef, _KeyField)
);

CREATE TABLE dbo._Document50
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,
    _Date_Time    datetime2(0)  NOT NULL,
    _NumberPrefix datetime2(0)  NOT NULL,
    _Number       nchar(11)     NOT NULL,
    _Posted       binary(1)     NOT NULL,
    _Fld51RRef    binary(16)    NOT NULL,
    _Fld52RRef    binary(16)    NOT NULL,
    _Fld53        numeric(15, 2) NOT NULL,
    INDEX _Document50_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Document50_ByDocDate_TR (_Date_Time, _IDRRef),
    INDEX _Document50_ByDocNum_STR (_NumberPrefix, _Number, _IDRRef)
);

CREATE TABLE dbo._Document50_VT54
(
    _Document50_IDRRef binary(16) NOT NULL,
    _KeyField     binary(4)     NOT NULL,
    _LineNo55     numeric(5, 0) NOT NULL,
    _Fld56RRef    binary(16)    NOT NULL,
    _Fld57        numeric(15, 3) NOT NULL,
    _Fld58        numeric(15, 2) NOT NULL,
    _Fld59        numeric(15, 2) NOT NULL,
    INDEX _Document50_VT54_ByKey UNIQUE CLUSTERED (_Document50_IDRRef, _KeyField)
);

CREATE TABLE dbo._Document60
(
    _IDRRef       binary(16)    NOT NULL,
    _Version      rowversion    NOT NULL,
    _Marked       binary(1)     NOT NULL,
    _Date_Time    datetime2(0)  NOT NULL,
    _NumberPrefix datetime2(0)  NOT NULL,
    _Number       nchar(11)     NOT NULL,
    _Posted       binary(1)     NOT NULL,
    _Fld61RRef    binary(16)    NOT NULL,
    _Fld62RRef    binary(16)    NOT NULL,
    INDEX _Document60_ByKey UNIQUE CLUSTERED (_IDRRef),
    INDEX _Document60_ByDocDate_TR (_Date_Time, _IDRRef),
    INDEX _Document60_ByDocNum_STR (_NumberPrefix, _Number, _IDRRef)
);

CREATE TABLE dbo._Document60_VT64
(
    _Document60_IDRRef binary(16) NOT NULL,
    _KeyField     binary(4)     NOT NULL,
    _LineNo65     numeric(5, 0) NOT NULL,
    _Fld66RRef    binary(16)    NOT NULL,
    _Fld67        numeric(15, 3) NOT NULL,
    INDEX _Document60_VT64_ByKey UNIQUE CLUSTERED (_Document60_IDRRef, _KeyField)
);
GO
-- The register of goods in each place. Every document writes its movements here, and beside them the platform keeps
-- the totals: one row per month, and one for the present under the date 3999-11-01, which is 5999-11-01 in here.
CREATE TABLE dbo._AccumRg70
(
    _Period       datetime2(0)  NOT NULL,
    _RecorderTRef binary(4)     NOT NULL,       -- the document's table, 0x00000028 is _Document40
    _RecorderRRef binary(16)    NOT NULL,
    _LineNo       numeric(9, 0) NOT NULL,
    _Active       binary(1)     NOT NULL,
    _RecordKind   numeric(1, 0) NOT NULL,       -- 0 came in, 1 went out
    _Fld71RRef    binary(16)    NOT NULL,
    _Fld72RRef    binary(16)    NOT NULL,
    _Fld73        numeric(15, 3) NOT NULL,
    INDEX _AccumRg70_ByPeriod_TRRN UNIQUE CLUSTERED (_Period, _RecorderTRef, _RecorderRRef, _LineNo),
    INDEX _AccumRg70_ByRecorder_RN UNIQUE (_RecorderTRef, _RecorderRRef, _LineNo),
    INDEX _AccumRg70_ByDims_RRT (_Fld71RRef, _Fld72RRef, _Period, _RecorderTRef, _RecorderRRef, _LineNo)
);

CREATE TABLE dbo._AccumRgT74
(
    _Period       datetime2(0)  NOT NULL,
    _Fld71RRef    binary(16)    NOT NULL,
    _Fld72RRef    binary(16)    NOT NULL,
    _Fld73        numeric(21, 3) NOT NULL,
    _Splitter     numeric(10, 0) NOT NULL,
    INDEX _AccumRgT74_ByDims_TRRN UNIQUE CLUSTERED (_Period, _Fld71RRef, _Fld72RRef, _Splitter)
);

-- The register of sales. It has no balance, only turnover, and its totals are per month.
CREATE TABLE dbo._AccumRg80
(
    _Period       datetime2(0)  NOT NULL,
    _RecorderTRef binary(4)     NOT NULL,
    _RecorderRRef binary(16)    NOT NULL,
    _LineNo       numeric(9, 0) NOT NULL,
    _Active       binary(1)     NOT NULL,
    _Fld81RRef    binary(16)    NOT NULL,
    _Fld82RRef    binary(16)    NOT NULL,
    _Fld83        numeric(15, 3) NOT NULL,
    _Fld84        numeric(15, 2) NOT NULL,
    INDEX _AccumRg80_ByPeriod_TRRN UNIQUE CLUSTERED (_Period, _RecorderTRef, _RecorderRRef, _LineNo),
    INDEX _AccumRg80_ByRecorder_RN UNIQUE (_RecorderTRef, _RecorderRRef, _LineNo)
);

CREATE TABLE dbo._AccumRgTn85
(
    _Period       datetime2(0)  NOT NULL,
    _Fld81RRef    binary(16)    NOT NULL,
    _Fld82RRef    binary(16)    NOT NULL,
    _Fld83        numeric(21, 3) NOT NULL,
    _Fld84        numeric(21, 2) NOT NULL,
    _Splitter     numeric(10, 0) NOT NULL,
    INDEX _AccumRgTn85_ByDims_TRRN UNIQUE CLUSTERED (_Period, _Fld81RRef, _Fld82RRef, _Splitter)
);

-- Prices, each from its date on.
CREATE TABLE dbo._InfoRg90
(
    _Period       datetime2(0)  NOT NULL,
    _Fld91RRef    binary(16)    NOT NULL,
    _Fld92        numeric(15, 2) NOT NULL,
    INDEX _InfoRg90_ByDims_RT UNIQUE CLUSTERED (_Fld91RRef, _Period)
);
