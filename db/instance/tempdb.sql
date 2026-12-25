-- tempdb on a disk of its own, in one file for each core up to eight, all of one size: SQL Server fills files in
-- proportion to their free space, and the point of having several is that they are filled evenly.
-- The setup has already made as many files as there are cores. They move at the next start.
SET NOCOUNT ON;

DECLARE @Sql nvarchar(max);

SELECT @Sql = STRING_AGG(CONVERT(nvarchar(max), CONCAT(
    N'ALTER DATABASE tempdb MODIFY FILE (NAME = ', QUOTENAME(F.name),
    N', FILENAME = N''/sql/tempdb/', F.name, IIF(F.type = 1, N'.ldf', N'.ndf'),
    N''', SIZE = ', IIF(F.type = 1, N'128', N'64'), N'MB, FILEGROWTH = 64MB);')), NCHAR(10))
FROM sys.master_files AS F
WHERE F.database_id = 2 AND F.physical_name NOT LIKE N'/sql/tempdb/%';

IF @Sql IS NOT NULL
BEGIN
    EXEC sys.sp_executesql @Sql;
    PRINT N'changed: tempdb, from the next start on';
END;
