# Two of the three servers are gone

The last one has all the data and does nothing with it. That is right: from its side a broken switch looks the same as
two dead servers, and in the first case the other two are selling. Only a person can find out which it is.

## First

Make sure that the other two are off **and stay off**. Pull the plug, switch the port off, shut the virtual machines
down. If they came back by themselves they would be a majority, take the same address, and go on without anything that
happened in the meantime.

## The last server goes on alone

It refuses if one of the others still answers, or if it lacks work that was confirmed.

```bash
uv run opslab recover alone sql3
```

This switches its cluster off, takes the databases out of the group, opens them, and moves the address of the listener
by hand. Applications connect to the same name as before. The server also gets a note on its disk, and as long as that
is there `uv run opslab start` refuses to start the other two. A large database takes a while to open. If the command
was interrupted, type it again, and it goes on.

From this moment on there is one copy of everything, so:

```bash
uv run opslab sql sql3 "EXEC bak.BackupDatabases 'LOG', N'trade'"
```

If it says that confirmed work is missing, the server was not synchronized when the others died. Try to bring one of
them back first. Only if that is impossible, and somebody who may decide it has decided it:

```bash
uv run opslab recover alone sql3 --accept-loss
```

## Back to three

When the other two have power again, people go on working on the one:

```bash
uv run opslab recover three sql3
```

It asks first, and refuses unless that server works alone. Then the two are started with their cluster kept off, what
they had is thrown away, the group is made again around the server that has the data, and the databases are copied.
Until the first copy is complete there is nobody who could confirm a commit, so the primary confirms alone during that
time. The command switches that back at the end, and the alert `CommitsAlone` watches it.

The website's copy goes on by itself. Delayed copies and backup chains go on too.

Drill: `uv run opslab drill two-down`. It gives the person who decides 20 seconds, which is what it takes to make sure
of nothing. In real life this is the longest part.

<!-- measured: drill two-down -->
| After | What happened |
| --- | --- |
| 0.0 s | sql1, the primary, and sql2 have no power |
| 22.3 s | sql3 is alone. It has no majority and does nothing by itself, as it should |
| 52.4 s | sql3 works alone |
| 52.4 s | sql1 and sql2 get power again, and their cluster is kept off |
| 212.7 s | all three replicas have everything again |
| 225.8 s | checked: what changes now shows on the website, and nothing is missing there |

Measured on 2026-12-27 with 24 threads, 30 GiB of memory.
<!-- end -->
