-- For databases of 1C:Enterprise. Its tables are called _Document40 and its columns _Fld43, and SQL Server has no idea
-- what they are. The database itself does: the list of numbers is in Params, and the names are in Config, compressed.
-- All of this only reads, so it can run on a secondary replica or on a restored copy.
--
-- It was tried on the files that src/opslab/onec.py makes, not on a base of a real 1C server.

-- 1C deflates its files and leaves out the header that gzip has. With one in front DECOMPRESS takes them. The way
-- through XML is there because the text is UTF-8, which a varchar of this database cannot hold.
CREATE OR ALTER FUNCTION onec.FileText (@File varbinary(max))
RETURNS nvarchar(max)
AS
BEGIN
    DECLARE @Text varbinary(max) = IIF(SUBSTRING(@File, 1, 3) = 0xEFBBBF, @File, DECOMPRESS(0x1F8B0800000000000400 + @File));

    IF SUBSTRING(@Text, 1, 3) = 0xEFBBBF
        SET @Text = SUBSTRING(@Text, 4, 2147483647);
    RETURN TRY_CONVERT(xml, CONVERT(varbinary(max), '<?xml version="1.0" encoding="UTF-8"?><t><![CDATA[') + @Text
        + CONVERT(varbinary(max), ']]></t>')).value('(/t)[1]', 'nvarchar(max)');
END;
GO
-- In a file of the configuration a name follows right after the UUID of what it names: 1f0a...},"Склад"
CREATE OR ALTER FUNCTION onec.NameOf (@Text nvarchar(max), @Uuid nvarchar(36))
RETURNS TABLE
AS
RETURN
(
    SELECT SUBSTRING(@Text, P.Start, CHARINDEX(N'"', @Text, P.Start) - P.Start) AS Name
    FROM (SELECT NULLIF(CHARINDEX(@Uuid + N'},"', @Text), 0) + LEN(@Uuid) + 3 AS Start) AS P
    WHERE P.Start IS NOT NULL
);
GO
-- The list of all numbers of a database, as the text that 1C keeps it in. An extension of the configuration has a list
-- of its own, DBNames-Ext-1 and so on.
CREATE OR ALTER PROCEDURE onec.ReadNumbers
    @DatabaseName sysname,
    @List         nvarchar(max) OUTPUT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql', @Sql nvarchar(max);

    IF DB_ID(@DatabaseName) IS NULL
        THROW 55071, 'There is no database of that name.', 1;

    SET @List = NULL;
    SET @Sql = N'
        IF OBJECT_ID(N''dbo.Params'') IS NOT NULL
            SELECT @List = STRING_AGG(' + QUOTENAME(DB_NAME()) + N'.onec.FileText(BinaryData), N'''')
            FROM dbo.Params WHERE FileName LIKE N''DBNames%'';';
    EXEC @Execute @Sql, N'@List nvarchar(max) OUTPUT', @List = @List OUTPUT;
    IF @List IS NULL
        THROW 55091, 'This is not a database of 1C:Enterprise. It has no DBNames in a table called Params.', 1;
END;
GO
-- The same list as rows: 40, Document, e0575049-...
CREATE OR ALTER FUNCTION onec.Numbers (@List nvarchar(max))
RETURNS TABLE
AS
RETURN
(
    SELECT
        LEFT(P.value, 36) AS Uuid, SUBSTRING(P.value, 39, Q.Pos - 39) AS Kind,
        CONVERT(int, SUBSTRING(P.value, Q.Pos + 2, CHARINDEX(N'}', P.value) - Q.Pos - 2)) AS Number
    FROM STRING_SPLIT(@List, N'{') AS P
    CROSS APPLY (SELECT CHARINDEX(N'"', P.value, 39) AS Pos) AS Q
    WHERE P.value LIKE N'________-____-____-____-____________,"%",%}%'
);
GO
-- The tables of a 1C database with their names in the configuration, the largest first.
CREATE OR ALTER PROCEDURE onec.ShowObjects
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql', @List nvarchar(max);

    CREATE TABLE #Number (
        Uuid nvarchar(36) NOT NULL, Kind nvarchar(40) NOT NULL, Number int NOT NULL, INDEX IX (Number, Kind) INCLUDE (Uuid)
    );
    CREATE TABLE #Table (TableName sysname NOT NULL, Rows bigint NOT NULL, SizeMb decimal(18, 1) NOT NULL);
    CREATE TABLE #File (Uuid nvarchar(128) NOT NULL PRIMARY KEY, Data varbinary(max) NOT NULL, Text nvarchar(max) NULL);

    EXEC onec.ReadNumbers @DatabaseName = @DatabaseName, @List = @List OUTPUT;
    INSERT INTO #Number (Uuid, Kind, Number) SELECT Uuid, Kind, Number FROM onec.Numbers(@List);
    INSERT INTO #Table (TableName, Rows, SizeMb)
    EXEC @Execute N'
        SELECT T.name, SUM(IIF(S.index_id < 2, S.row_count, 0)), SUM(S.reserved_page_count) / 128.0
        FROM sys.tables AS T
        INNER JOIN sys.dm_db_partition_stats AS S ON S.object_id = T.object_id
        WHERE T.schema_id = 1 AND T.name LIKE N''[_][A-Z]%[0-9]''
        GROUP BY T.name;';

    -- _Document40_VT44 has an owner, _Document40, and a part of its own, VT44.
    SELECT T.TableName, T.Rows, T.SizeMb, O.Uuid AS OwnerUuid, N.Uuid, N.Kind
    INTO #Known
    FROM #Table AS T
    CROSS APPLY (SELECT CHARINDEX(N'_', T.TableName, 2) AS Second) AS S
    CROSS APPLY (SELECT IIF(S.Second = 0, SUBSTRING(T.TableName, 2, 128), SUBSTRING(T.TableName, 2, S.Second - 2)) AS OwnerPart,
        SUBSTRING(T.TableName, IIF(S.Second = 0, 2, S.Second + 1), 128) AS OwnPart) AS P
    CROSS APPLY (SELECT PATINDEX(N'%[0-9]%', P.OwnerPart) AS OwnerDigit, PATINDEX(N'%[0-9]%', P.OwnPart) AS OwnDigit) AS D
    LEFT JOIN #Number AS O
        ON O.Kind = LEFT(P.OwnerPart, D.OwnerDigit - 1) AND O.Number = TRY_CONVERT(int, SUBSTRING(P.OwnerPart, D.OwnerDigit, 20))
    LEFT JOIN #Number AS N
        ON N.Kind = LEFT(P.OwnPart, D.OwnDigit - 1) AND N.Number = TRY_CONVERT(int, SUBSTRING(P.OwnPart, D.OwnDigit, 20));

    INSERT INTO #File (Uuid, Data) EXEC @Execute N'
        SELECT FileName, BinaryData FROM dbo.Config
        WHERE FileName LIKE N''________-____-____-____-____________'' AND PartNo = 0;';
    DELETE FROM #File WHERE Uuid NOT IN (SELECT OwnerUuid FROM #Known WHERE OwnerUuid IS NOT NULL);
    UPDATE #File SET Text = onec.FileText(Data);

    SELECT
        K.TableName,
        CONCAT(
            O.Name, IIF(K.Uuid <> K.OwnerUuid, N'.' + P.Name, N''), CASE WHEN K.Kind LIKE N'AccumRgT%' THEN N' (totals)' END
        ) AS ObjectName,
        K.Rows, K.SizeMb
    FROM #Known AS K
    LEFT JOIN #File AS F ON F.Uuid = K.OwnerUuid
    OUTER APPLY onec.NameOf(F.Text, K.OwnerUuid) AS O
    OUTER APPLY onec.NameOf(F.Text, K.Uuid) AS P
    ORDER BY K.SizeMb DESC, K.TableName ASC;
END;
GO
-- The columns of one table with their names in the configuration, or with what the platform uses them for.
CREATE OR ALTER PROCEDURE onec.ShowFields
    @DatabaseName sysname,
    @TableName    sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql';
    DECLARE @Text nvarchar(max), @Owner nvarchar(36), @File varbinary(max);
    DECLARE @OwnerPart sysname, @Digit int, @List nvarchar(max);

    CREATE TABLE #Number (Uuid nvarchar(36) NOT NULL, Kind nvarchar(40) NOT NULL, Number int NOT NULL);
    CREATE TABLE #Column (Position int NOT NULL, ColumnName sysname NOT NULL, Type nvarchar(60) NOT NULL);

    EXEC onec.ReadNumbers @DatabaseName = @DatabaseName, @List = @List OUTPUT;
    INSERT INTO #Number (Uuid, Kind, Number) SELECT Uuid, Kind, Number FROM onec.Numbers(@List);
    INSERT INTO #Column (Position, ColumnName, Type)
    EXEC @Execute N'
        SELECT column_id, name, CASE TYPE_NAME(user_type_id)
            WHEN N''numeric'' THEN CONCAT(N''numeric('', precision, N'', '', scale, N'')'')
            WHEN N''datetime2'' THEN CONCAT(N''datetime2('', scale, N'')'')
            WHEN N''timestamp'' THEN N''rowversion''
            WHEN N''int'' THEN N''int''
            ELSE CONCAT(TYPE_NAME(user_type_id), N''('', IIF(max_length = -1, N''max'',
                CONVERT(nvarchar(10), max_length / IIF(TYPE_NAME(user_type_id) LIKE N''n%char'', 2, 1))), N'')'') END
        FROM sys.columns WHERE object_id = OBJECT_ID(N''dbo.'' + QUOTENAME(@TableName));', N'@TableName sysname', @TableName = @TableName;
    IF @@ROWCOUNT = 0
        THROW 55092, 'There is no table of that name in this database.', 1;

    SET @OwnerPart = SUBSTRING(@TableName, 2, COALESCE(NULLIF(CHARINDEX(N'_', @TableName, 2), 0), 129) - 2);
    SET @Digit = PATINDEX(N'%[0-9]%', @OwnerPart);
    IF @Digit > 1
        SELECT @Owner = Uuid FROM #Number
        WHERE Kind = LEFT(@OwnerPart, @Digit - 1) AND Number = TRY_CONVERT(int, SUBSTRING(@OwnerPart, @Digit, 20));
    EXEC @Execute N'SELECT @File = BinaryData FROM dbo.Config WHERE FileName = @Owner AND PartNo = 0;',
        N'@Owner nvarchar(36), @File varbinary(max) OUTPUT', @Owner = @Owner, @File = @File OUTPUT;
    SET @Text = onec.FileText(@File);

    SELECT
        C.ColumnName, COALESCE(F.Name, S.Meaning) AS Meaning,
        CASE WHEN C.ColumnName LIKE N'%RRef' AND S.Meaning IS NULL THEN N'a link to a row' ELSE C.Type END AS Type
    FROM #Column AS C
    CROSS APPLY (SELECT PATINDEX(N'[_]Fld[0-9]%', C.ColumnName) AS IsField, SUBSTRING(C.ColumnName, 5, 128) + N'x' AS Rest) AS R
    LEFT JOIN #Number AS N
        ON R.IsField = 1 AND N.Kind = N'Fld' AND N.Number = TRY_CONVERT(int, LEFT(R.Rest, PATINDEX(N'%[^0-9]%', R.Rest) - 1))
    OUTER APPLY onec.NameOf(@Text, N.Uuid) AS F
    LEFT JOIN
    (
        VALUES
            (N'[_]IDRRef', N'the key'), (N'[_]Version', N'changes with every write'), (N'[_]Marked', N'marked for deletion'),
            (N'[_]ParentIDRRef', N'the folder it is in'), (N'[_]Folder', N'0x00 for a folder'), (N'[_]Code', N'the code'),
            (N'[_]Description', N'the name'), (N'[_]Date[_]Time', N'when; 2000 years ahead'),
            (N'[_]NumberPrefix', N'the period of the numbers'), (N'[_]Number', N'the number'),
            (N'[_]Posted', N'0x01: its movements are in the registers'), (N'[_]Period', N'when; 2000 years ahead'),
            (N'[_]RecorderTRef', N'which kind of document made it'), (N'[_]RecorderRRef', N'which document made it'),
            (N'[_]LineNo%', N'the line'),
            (N'[_]KeyField', N'the key of the line'), (N'[_]Active', N'0x01: counts'), (N'[_]RecordKind', N'0 came in, 1 went out'),
            (N'[_]Splitter', N'several rows for one total, against waiting'), (N'[_]EnumOrder', N'the order'),
            (N'[_]%[_]IDRRef', N'the document it belongs to')
    ) AS S (Pattern, Meaning) ON C.ColumnName LIKE S.Pattern
    ORDER BY C.Position;
END;
GO
-- A register keeps its present balance in a table of totals. The two must agree. They stop agreeing when somebody
-- changes a table by hand, and from then on the program refuses sales of goods that are on the shelf, or sells what
-- is not there. Finds every register of balances and compares them all. 1C recalculates totals itself ("Testing and
-- fixing" in the designer), so nothing is corrected here.
--
-- Takes every number among a register's fields for a quantity and everything else for what the balance is kept by.
CREATE OR ALTER PROCEDURE onec.CheckTotals
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @Execute nvarchar(300) = QUOTENAME(@DatabaseName) + N'.sys.sp_executesql', @RunId bigint, @Detail nvarchar(2048);
    DECLARE @Register sysname, @Totals sysname, @Fields nvarchar(max), @Sums nvarchar(max), @Kept nvarchar(max);
    DECLARE @Differs nvarchar(max), @Same nvarchar(max);
    DECLARE @Sql nvarchar(max), @List nvarchar(max), @Rows int, @Wrong int = 0, @Checked int = 0;

    CREATE TABLE #Number (Uuid nvarchar(36) NOT NULL, Kind nvarchar(40) NOT NULL, Number int NOT NULL);
    CREATE TABLE #Column (TableName sysname NOT NULL, ColumnName sysname NOT NULL, IsNumber bit NOT NULL, Position int NOT NULL);

    EXEC onec.ReadNumbers @DatabaseName = @DatabaseName, @List = @List OUTPUT;
    INSERT INTO #Number (Uuid, Kind, Number) SELECT Uuid, Kind, Number FROM onec.Numbers(@List);
    INSERT INTO #Column (TableName, ColumnName, IsNumber, Position)
    EXEC @Execute N'
        SELECT T.name, C.name, IIF(C.system_type_id = 108, 1, 0), C.column_id
        FROM sys.tables AS T INNER JOIN sys.columns AS C ON C.object_id = T.object_id WHERE T.name LIKE N''[_]AccumRg%'';';

    EXEC ops.StartRun @Task = N'totals of registers', @DatabaseName = @DatabaseName, @RunId = @RunId OUTPUT;
    DECLARE Balance CURSOR LOCAL STATIC FOR
        SELECT CONCAT(N'_AccumRg', R.Number), CONCAT(N'_AccumRgT', T.Number)
        FROM #Number AS R
        INNER JOIN #Number AS T ON T.Uuid = R.Uuid AND T.Kind = N'AccumRgT'
        WHERE
            R.Kind = N'AccumRg'
            AND EXISTS (
                SELECT 1 FROM #Column AS C WHERE C.TableName = CONCAT(N'_AccumRg', R.Number) AND C.ColumnName = N'_RecordKind'
            );
    -- An error in a statement that is put together here ends nothing by itself. Without the TRY the check would go on, and
    -- write down that all is well.
    BEGIN TRY
        OPEN Balance;
        FETCH NEXT FROM Balance INTO @Register, @Totals;
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT
                @Fields = STRING_AGG(IIF(IsNumber = 0, QUOTENAME(ColumnName), NULL), N', '),
                @Same = STRING_AGG(
                    IIF(IsNumber = 0, CONCAT(N'T.', QUOTENAME(ColumnName), N' = M.', QUOTENAME(ColumnName)), NULL), N' AND '
                ),
                @Sums = STRING_AGG(IIF(IsNumber = 1, CONCAT(
                    N'SUM(IIF(_RecordKind = 0, ', QUOTENAME(ColumnName), N', -', QUOTENAME(ColumnName), N')) AS ', QUOTENAME(ColumnName)
                ), NULL), N', '),
                @Kept = STRING_AGG(IIF(IsNumber = 1, CONCAT(N'SUM(', QUOTENAME(ColumnName), N') AS ', QUOTENAME(ColumnName)), NULL), N', '),
                @Differs = STRING_AGG(IIF(IsNumber = 1, CONCAT(
                    N'COALESCE(M.', QUOTENAME(ColumnName), N', 0) <> COALESCE(T.', QUOTENAME(ColumnName), N', 0)'
                ), NULL), N' OR ')
            FROM #Column
            WHERE TableName = @Totals AND ColumnName LIKE N'[_]Fld%';
            SET @Sql = CONCAT(N'
                SELECT @Rows = COUNT(*)
                FROM (
                    SELECT ', @Fields, N', ', @Sums, N' FROM dbo.', QUOTENAME(@Register), N'
                    WHERE _Active = 0x01 GROUP BY ', @Fields, N'
                ) AS M
                FULL JOIN (
                    SELECT ', @Fields, N', ', @Kept, N' FROM dbo.', QUOTENAME(@Totals), N'
                    WHERE _Period = ''59991101'' GROUP BY ', @Fields, N'
                ) AS T
                    ON ', @Same, N'
                WHERE ', @Differs, N';');
            EXEC @Execute @Sql, N'@Rows int OUTPUT', @Rows = @Rows OUTPUT;
            SET @Checked += 1;
            IF @Rows > 0
            BEGIN
                SET @Wrong += 1;
                SET @Detail = CONCAT(@Detail + N', ', @Register, N': ', @Rows);
            END;
            FETCH NEXT FROM Balance INTO @Register, @Totals;
        END;
    END TRY
    BEGIN CATCH
        SET @Detail = ops.CaughtError();
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;
        EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        THROW;
    END CATCH;
    IF @Wrong > 0
    BEGIN
        SET @Detail = CONCAT(N'Totals that do not agree with the movements: ', @Detail, N'. docs/runbooks/register-totals.md');
        EXEC ops.FinishRun @RunId = @RunId, @Error = @Detail;
        THROW 55094, @Detail, 1;
    END;
    SET @Detail = CONCAT(@Checked, N' registers');
    EXEC ops.FinishRun @RunId = @RunId, @Detail = @Detail;
END;
