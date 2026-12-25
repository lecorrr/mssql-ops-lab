-- What the service centre's program calls. Each procedure is one transaction, and answers a mistake with an error of
-- its own number, which the program can show to a person.

CREATE OR ALTER PROCEDURE api.OpenOrder
    @FullName     nvarchar(100),
    @Phone        varchar(16),
    @SerialNumber varchar(30),
    @ItemCode     nvarchar(11),
    @SoldOn       date,
    @Problem      nvarchar(400),
    @OrderNumber  varchar(12) OUTPUT
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @CustomerId int, @DeviceId int, @OrderId int, @Today date = SYSUTCDATETIME();

    IF @SoldOn > @Today
        THROW 56010, 'The receipt is from the future.', 1;

    BEGIN TRY
        BEGIN TRANSACTION;
        -- The lock is held to the end, so that two counters do not enter the same customer or device twice.
        SELECT @CustomerId = CustomerId FROM repair.Customer WITH (UPDLOCK, HOLDLOCK) WHERE Phone = @Phone;
        IF @CustomerId IS NULL
        BEGIN
            INSERT INTO repair.Customer (FullName, Phone) VALUES (@FullName, @Phone);
            SET @CustomerId = SCOPE_IDENTITY();
        END;

        SELECT @DeviceId = DeviceId FROM repair.Device WITH (UPDLOCK, HOLDLOCK) WHERE SerialNumber = @SerialNumber;
        IF @DeviceId IS NULL
        BEGIN
            INSERT INTO repair.Device (SerialNumber, ItemCode, SoldOn, GuaranteeMonths)
            VALUES (@SerialNumber, @ItemCode, @SoldOn, 36);
            SET @DeviceId = SCOPE_IDENTITY();
        END;
        ELSE IF EXISTS (SELECT 1 FROM repair.RepairOrder WHERE DeviceId = @DeviceId AND ClosedAt IS NULL)
            THROW 56011, 'This device is in repair already.', 1;

        INSERT INTO repair.RepairOrder (CustomerId, DeviceId, Problem, UnderGuarantee)
        SELECT @CustomerId, D.DeviceId, @Problem, IIF(repair.GuaranteeEnd(D.SoldOn, D.GuaranteeMonths) >= @Today, 1, 0)
        FROM repair.Device AS D
        WHERE D.DeviceId = @DeviceId;
        SET @OrderId = SCOPE_IDENTITY();
        SELECT @OrderNumber = OrderNumber FROM repair.RepairOrder WHERE OrderId = @OrderId;
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;
        THROW;
    END CATCH;
END;
GO
CREATE OR ALTER PROCEDURE api.MoveOrder
    @OrderNumber varchar(12),
    @Status      varchar(12)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    UPDATE O
    SET Status = S.Status, ClosedAt = IIF(S.IsFinal = 1, SYSUTCDATETIME(), NULL)
    FROM repair.RepairOrder AS O
    INNER JOIN repair.Status AS S ON S.Status = @Status
    WHERE O.OrderNumber = @OrderNumber AND O.ClosedAt IS NULL;
    IF @@ROWCOUNT = 0
        THROW 56012, 'There is no open order with that number, or no such state.', 1;
END;
GO
CREATE OR ALTER PROCEDURE api.UsePart
    @OrderNumber varchar(12),
    @PartCode    varchar(20),
    @Quantity    smallint
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE @OrderId int, @PartId int, @Price decimal(10, 2);

    SELECT @OrderId = OrderId FROM repair.RepairOrder WHERE OrderNumber = @OrderNumber AND Status = 'repairing';
    IF @OrderId IS NULL
        THROW 56013, 'Parts can be used while an order is being repaired, and this one is not.', 1;
    SELECT @PartId = PartId, @Price = Price FROM repair.Part WHERE Code = @PartCode;
    IF @PartId IS NULL
        THROW 56014, 'There is no part with that code.', 1;

    BEGIN TRY
        BEGIN TRANSACTION;
        UPDATE repair.OrderPart WITH (UPDLOCK, HOLDLOCK) SET Quantity += @Quantity WHERE OrderId = @OrderId AND PartId = @PartId;
        IF @@ROWCOUNT = 0
            INSERT INTO repair.OrderPart (OrderId, PartId, Quantity, Price) VALUES (@OrderId, @PartId, @Quantity, @Price);
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRANSACTION;
        IF ERROR_NUMBER() = 547 AND ERROR_MESSAGE() LIKE '%CK_Part_StockIsNotNegative%'
            THROW 56015, 'There are not enough of this part in stock.', 1;
        THROW;
    END CATCH;
END;
GO
-- One order with its cost and its history, newest first.
CREATE OR ALTER PROCEDURE api.ShowOrder
    @OrderNumber varchar(12)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    SELECT
        O.OrderNumber, C.FullName, D.SerialNumber, D.ItemCode, S.Meaning AS Status, O.ReceivedAt, O.ClosedAt, O.UnderGuarantee,
        T.PartsCost, T.CustomerPays
    FROM repair.RepairOrder AS O
    INNER JOIN repair.Customer AS C ON C.CustomerId = O.CustomerId
    INNER JOIN repair.Device AS D ON D.DeviceId = O.DeviceId
    INNER JOIN repair.Status AS S ON S.Status = O.Status
    CROSS APPLY repair.OrderCost(O.OrderId) AS T
    WHERE O.OrderNumber = @OrderNumber;
    IF @@ROWCOUNT = 0
        THROW 56016, 'There is no order with that number.', 1;

    SELECT H.ChangedAt, H.FromStatus, H.ToStatus
    FROM repair.StatusChange AS H
    INNER JOIN repair.RepairOrder AS O ON O.OrderId = H.OrderId
    WHERE O.OrderNumber = @OrderNumber
    ORDER BY H.ChangeId DESC;
END;
