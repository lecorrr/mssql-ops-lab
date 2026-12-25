-- Rules that have to hold whoever changes the table: a program, a script, or a person in a hurry. A trigger runs once
-- for a statement and not once for a row, so each of these works with any number of rows.

-- An order only goes from one state to the next as repair.AllowedStep says. Every step is written down, and the
-- website's table follows.
CREATE OR ALTER TRIGGER repair.OrderStatusFollowsTheRules ON repair.RepairOrder
AFTER INSERT, UPDATE
AS
BEGIN
    IF ROWCOUNT_BIG() = 0 OR NOT UPDATE (Status)
        RETURN;
    SET NOCOUNT ON;

    DECLARE @Message nvarchar(400);

    SELECT TOP (1) @Message = CONCAT(N'Order ', I.OrderNumber, N' cannot go from ', D.Status, N' to ', I.Status, N'.')
    FROM inserted AS I
    INNER JOIN deleted AS D ON D.OrderId = I.OrderId AND D.Status <> I.Status
    WHERE NOT EXISTS (SELECT 1 FROM repair.AllowedStep AS A WHERE A.FromStatus = D.Status AND A.ToStatus = I.Status)
    ORDER BY I.OrderId;
    IF @Message IS NOT NULL
        THROW 56001, @Message, 1;

    INSERT INTO repair.StatusChange (OrderId, FromStatus, ToStatus)
    SELECT I.OrderId, D.Status, I.Status
    FROM inserted AS I
    LEFT JOIN deleted AS D ON D.OrderId = I.OrderId
    WHERE D.Status IS NULL OR D.Status <> I.Status;

    UPDATE W
    SET Status = I.Status, Meaning = S.Meaning, ChangedAt = SYSUTCDATETIME()
    FROM web.OrderStatus AS W
    INNER JOIN inserted AS I ON I.OrderNumber = W.OrderNumber AND I.Status <> W.Status
    INNER JOIN repair.Status AS S ON S.Status = I.Status;

    INSERT INTO web.OrderStatus (OrderNumber, Status, Meaning, ChangedAt)
    SELECT I.OrderNumber, I.Status, S.Meaning, SYSUTCDATETIME()
    FROM inserted AS I
    INNER JOIN repair.Status AS S ON S.Status = I.Status
    WHERE NOT EXISTS (SELECT 1 FROM web.OrderStatus AS W WHERE W.OrderNumber = I.OrderNumber);
END;
GO
-- A part that is put into an order leaves the stock, and one that is taken out again comes back. CK_Part_StockIsNotNegative
-- stops the statement when there are not enough.
CREATE OR ALTER TRIGGER repair.PartsLeaveTheStock ON repair.OrderPart
AFTER INSERT, UPDATE, DELETE
AS
BEGIN
    IF ROWCOUNT_BIG() = 0
        RETURN;
    SET NOCOUNT ON;

    UPDATE P
    SET InStock = P.InStock - U.Quantity
    FROM repair.Part AS P
    INNER JOIN
    (
        SELECT C.PartId, SUM(C.Quantity) AS Quantity
        FROM
        (
            SELECT I.PartId, CONVERT(int, I.Quantity) AS Quantity FROM inserted AS I
            UNION ALL
            SELECT D.PartId, -CONVERT(int, D.Quantity) FROM deleted AS D
        ) AS C
        GROUP BY C.PartId
        HAVING SUM(C.Quantity) <> 0
    ) AS U ON U.PartId = P.PartId;
END;
GO
-- The history is what a customer's complaint is answered with. It only grows.
CREATE OR ALTER TRIGGER repair.HistoryIsNotRewritten ON repair.StatusChange
INSTEAD OF UPDATE, DELETE
AS
BEGIN
    IF ROWCOUNT_BIG() > 0
        THROW 56002, 'The history of an order cannot be changed.', 1;
END;
