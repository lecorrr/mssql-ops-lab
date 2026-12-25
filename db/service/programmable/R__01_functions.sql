-- Up to which day a device is repaired for free. NULL without a receipt.
CREATE OR ALTER FUNCTION repair.GuaranteeEnd (@SoldOn date, @Months tinyint)
RETURNS date
WITH SCHEMABINDING
AS
BEGIN
    RETURN DATEADD(DAY, -1, DATEADD(MONTH, @Months, @SoldOn));
END;
GO
-- What an order costs the customer. One row for each order, so it can be joined.
CREATE OR ALTER FUNCTION repair.OrderCost (@OrderId int)
RETURNS TABLE
WITH SCHEMABINDING
AS
RETURN
(
    SELECT
        COALESCE(SUM(P.Quantity * P.Price), 0) AS PartsCost,
        IIF(MAX(CONVERT(tinyint, O.UnderGuarantee)) = 1, 0, COALESCE(SUM(P.Quantity * P.Price), 0)) AS CustomerPays
    FROM repair.RepairOrder AS O
    LEFT JOIN repair.OrderPart AS P ON P.OrderId = O.OrderId
    WHERE O.OrderId = @OrderId
);
