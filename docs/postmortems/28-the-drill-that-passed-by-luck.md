# 28 The drill that passed by luck

Two of three servers are gone, a person lets the last one go on alone, and later the other two come back. The drill for
this had passed. Three days later, on a new lab, it ended with "The website does not have everything after 180 s". **On
a new lab it could never have passed.**

## What happened

All three replicas were complete again, and people could sell. Only the website showed old states, and nothing would
have changed that. The agent that reads the log tried again every minute and got the same answer: "The database is not
published" (error 18757).

## Why

A secondary that leaves its group has its databases in the middle of a restore. The last server opens them with
`RESTORE DATABASE … WITH RECOVERY`. If the publication was made on another server, SQL Server takes them for copies that
somebody has restored elsewhere, and removes everything that belongs to replication. It does not say so. With
`KEEP_REPLICATION` it leaves it as it is.

The rule is sensible for a copy. In a group the publication belongs to all three, and each of them can be the one that
is left.

## How it was missed

A new lab makes its publication on `sql1`, and in this drill the last server is always `sql2` or `sql3`. So the first
pass can only have been luck: some drills [make the publication anew](04-the-forgotten-publication.md) on whichever
server is the primary at that moment, and one of them had come before.

And the pipeline, which has a new lab every time, did not run this drill.

## What has changed

- `opslab recover alone sql3` opens the databases with `KEEP_REPLICATION`. The website even gets every change while the
  last server works alone.
- The pipeline runs `two-down` too, on a lab that has just been made.
- [The website shows old states](../runbooks/replication-behind.md) knows this error now. What it says was tried in
  exactly this state, and after 36 seconds the website had everything.
