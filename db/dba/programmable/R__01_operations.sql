-- Every task writes down when it began, how it ended and what it did. A row that is still 'running' long after its
-- task should have ended belongs to a server that went down meanwhile.
CREATE OR ALTER PROCEDURE ops.StartRun
    @Task         nvarchar(60),
    @DatabaseName sysname = NULL,
    @RunId        bigint OUTPUT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    INSERT INTO ops.Run (Task, DatabaseName) VALUES (@Task, @DatabaseName);
    SET @RunId = SCOPE_IDENTITY();
END;
GO
CREATE OR ALTER PROCEDURE ops.FinishRun
    @RunId  bigint,
    @Error  nvarchar(2048) = NULL,
    @Detail nvarchar(2048) = NULL
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE ops.Run
    SET FinishedAt = SYSUTCDATETIME(),
        Outcome = IIF(@Error IS NULL, 'succeeded', 'failed'),
        Detail = COALESCE(@Error, @Detail)
    WHERE RunId = @RunId;
END;
GO
-- What a CATCH block can write down about the error that it has caught. BACKUP and RESTORE send two or more, first the
-- reason and last "is terminating abnormally" (3013), and a CATCH block only sees the last. A bare THROW passes on all.
CREATE OR ALTER FUNCTION ops.CaughtError ()
RETURNS nvarchar(2048)
AS
BEGIN
    RETURN CONCAT(N'Error ', ERROR_NUMBER(), N': ', ERROR_MESSAGE(),
        IIF(ERROR_NUMBER() = 3013, N' The history of the Agent''s job has the reason.', N''));
END;
GO
-- PRIMARY or SECONDARY in the availability group, and ALONE for a database that is not in it.
CREATE OR ALTER FUNCTION ops.DatabaseRole (@DatabaseName sysname)
RETURNS varchar(10)
AS
BEGIN
    RETURN COALESCE(
        (
            SELECT CASE S.role WHEN 1 THEN 'PRIMARY' WHEN 2 THEN 'SECONDARY' ELSE 'RESOLVING' END
            FROM sys.databases AS D
            INNER JOIN sys.dm_hadr_availability_replica_states AS S
                ON S.replica_id = D.replica_id AND S.is_local = 1
            WHERE D.name = @DatabaseName
        ), 'ALONE');
END;
GO
-- For a program that reads from a replica and must not miss anything: returns when this replica shows everything that
-- the primary had confirmed when it was called. Fails if that takes too long.
CREATE OR ALTER PROCEDURE ops.WaitForReplica
    @DatabaseName sysname
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @AskedAt datetime2(3) = SYSDATETIME(), @CompleteUntil datetime2(3);

    EXEC bak.WaitForRedo @DatabaseName = @DatabaseName, @CompleteUntil = @CompleteUntil OUTPUT;
    IF @CompleteUntil IS NULL OR @CompleteUntil < @AskedAt
        THROW 55011, 'This replica does not have everything yet that the primary has confirmed. Try again, or read from the primary.', 1;
END;
GO
