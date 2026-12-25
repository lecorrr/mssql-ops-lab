# The warehouse is not loaded, or a price list was refused

Alerts: `WarehouseLoadOverdue`, `PriceListRefused`

Reports show old numbers. Nobody who sells notices anything.

## First

```bash
uv run opslab sql sql4 --database dwh "SELECT TOP (10) RunId, Package, FileName, StartedAt, Outcome, RowsRead, RowsWritten, RowsRejected, Error FROM etl.Run ORDER BY RunId DESC"
```

If the last run is hours old, the timer does not run:

```bash
uv run opslab shell sql4 "systemctl status warehouse-load.timer --no-pager; journalctl --unit warehouse-load.service --lines 60 --no-pager --output cat"
```

## A package fails

A load that fails has changed nothing that anybody can see: the rows go to a separate table first and move over in one
transaction. The next run begins where the last good one ended. So after the repair just start it again:

```bash
uv run opslab shell sql4 "systemctl start warehouse-load.service"
```

| The error is about | What to do |
|---|---|
| 55011, "does not have everything yet" | The packages read from a secondary replica, and it is behind: [replica-not-synchronized](replica-not-synchronized.md) |
| 57004, "came in empty" | A list of goods, shops or customers had no rows. That is never true, so nothing was changed. Look at the trade system first |
| 57006, "not all rows have arrived" | The connection broke in the middle. Start it again |
| a login or a certificate | `uv run opslab servers` brings both back |

Price lists wait in `/srv/etl/inbox` until the other two packages have worked. One that was cut off while it was read
lies in `/srv/etl/work`, and the next run begins with it.

After the databases of the group came out of a backup there is nothing to do. The next run notices that the numbers of
its last run belong to another history, and reads everything again.

## A price list was refused

A supplier sent a file with something in it that cannot be right. None of its prices was taken over. The file is in
`/srv/etl/refused`, and every line that is wrong is here with the reason:

```bash
uv run opslab sql sql4 --database dwh "SELECT TOP (50) * FROM etl.RejectedRow ORDER BY RejectedRowId DESC"
```

Have the supplier send a better one. The alert ends with the next list that is accepted.

## Do the numbers agree?

```bash
uv run opslab verify
```

It compares the warehouse with the trade system's register of sales, month by month.
