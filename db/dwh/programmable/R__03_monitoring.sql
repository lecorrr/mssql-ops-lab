-- What the monitoring reads from this server beside the views of the dba database.

-- Every package that runs by itself, and how long ago it last succeeded. A price list comes when a supplier sends one,
-- so it has no limit.
CREATE OR ALTER VIEW mon.WarehouseLoad
AS
SELECT
    P.Package, P.AllowedS, DATEDIFF(SECOND, Success.FinishedAt, SYSUTCDATETIME()) AS SinceSuccessS,
    CONVERT(int, IIF(LastOne.Outcome = 'failed', 1, 0)) AS LastFailed, LastOne.RowsRead, LastOne.RowsRejected
FROM (VALUES ('Dimensions', 1200), ('Sales', 1200), ('SupplierPrices', NULL)) AS P (Package, AllowedS)
OUTER APPLY (SELECT MAX(R.FinishedAt) AS FinishedAt FROM etl.Run AS R WHERE R.Package = P.Package AND R.Outcome = 'succeeded') AS Success
OUTER APPLY
(
    SELECT TOP (1) R.Outcome, R.RowsRead, R.RowsRejected FROM etl.Run AS R
    WHERE R.Package = P.Package AND R.Outcome <> 'running'
    ORDER BY R.RunId DESC
) AS LastOne;
GO
CREATE OR ALTER VIEW mon.WebsiteDelay
AS
SELECT DATEDIFF(SECOND, BeatAt, SYSUTCDATETIME()) AS DelayS FROM web.dbo.Heartbeat;
