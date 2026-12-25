# The totals do not agree with the movements

Error 55094 from `onec.CheckTotals`, or `uv run opslab verify` says so.

A register keeps each movement of goods, and beside them the totals for every month, so that nobody has to add up five
years to know what is on a shelf. The two do not agree. Prices, reports and the question "is there one left?" use the
totals, so they are wrong. The movements are the truth.

## First

Which register, which month, how much?

```bash
uv run opslab sql trade-ag "EXEC onec.CheckTotals N'trade'"
```

## Then

In a real 1C system this is work for the platform, and not for SQL. Its administrator recalculates the totals in the
Designer ("Testing and repair", "Recalculation of totals"), or for one register in the enterprise mode under "Totals
management". Nobody should work meanwhile. Tables are never corrected by hand: the platform keeps more in step than one
can see, and changing its tables directly is not supported.

This lab has no platform that could do it. Here the way back is the past ([undo-a-mistake](undo-a-mistake.md)), or a new
history:

```bash
uv run opslab load --replace
```

## Afterwards

Why did it happen? Usually somebody has changed the tables directly. Ask the audit, and take the right away from whoever
has it.

```bash
uv run opslab sql trade-ag "EXEC sec.ShowChanges"
```
