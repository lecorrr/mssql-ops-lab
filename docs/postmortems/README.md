# Postmortems

What went wrong while this lab was built and rehearsed. Nobody was hurt and no real shop stood still, but every one of
these happened here, was measured here, and would have happened in a company too. Each page says how it was noticed, why
it happened, and which test, alert or guard keeps it from coming back.

| What | What it cost, or would have |
|---|---|
| [01 A changed timeout](01-a-changed-timeout.md) | 75 seconds without sales, for a setting that should have changed nothing |
| [02 Ten seconds for a secondary](02-ten-seconds-for-a-secondary.md) | Every planned restart of a *secondary* stopped all sales |
| [03 The silent two seconds](03-the-silent-two-seconds.md) | A restore without an error, and without the last confirmed sales |
| [04 The forgotten publication](04-the-forgotten-publication.md) | A new server switched replication off for good, without an error |
| [05 The log backup that was there and was not used](05-the-unused-log-backup.md) | After one restore the next one would have ended hours too early |
| [06 The slow return](06-the-slow-return.md) | Three minutes with one replica less after every planned move |
| [07 The second outage](07-the-second-outage.md) | A repaired server took the primary role back, and sales stopped again |
| [08 The copy that could not be dropped](08-the-copy-that-could-not-be-dropped.md) | Restore drills that work until the day replication is set up, and half a copy that nobody would have noticed |
| [09 The warehouse that would have skipped sales](09-the-skipped-sales.md) | Wrong reports after a restore, for ever, and no error |
| [10 The false alarm about logins](10-the-false-alarm-about-logins.md) | An alert that everybody learns to ignore |
| [11 The ignored stop](11-the-ignored-stop.md) | A restart that hung for five minutes |
| [12 The replication that only looked fine](12-the-replication-that-only-looked-fine.md) | A failover after which the website shows old states |
| [13 The checks that were in the way](13-the-checks-in-the-way.md) | Two minutes without sales when the primary hangs, and a first repair that was only lucky |
| [14 The log backup that waited for its turn](14-the-missed-turn.md) | 25 minutes without a log backup, where five are promised |
| [15 The cluster that took its time](15-the-cluster-that-took-its-time.md) | Ten seconds more in a failover whenever the servers are busy, and after some starts in every one |
| [16 The check that left its helper behind](16-the-check-that-left-its-helper-behind.md) | After 18 hours no program on the computer could have been started any more |
| [17 The recovery that nobody needed](17-the-recovery-that-nobody-needed.md) | 13 minutes without a primary, because of a command that is meant for the worst day |
| [18 The store's back door](18-the-stores-back-door.md) | All backups, locked or not, if somebody had taken over a server |
| [19 The impatient cluster](19-the-impatient-cluster.md) | Four minutes until people could sell again after a real power cut, where a little more than two are enough |
| [20 The cancelled check](20-the-cancelled-check.md) | Four minutes almost without a primary, after two commands of which each promised that nobody would notice |
| [21 The copy that nobody made](21-the-copy-that-nobody-made.md) | A new server that gets no data, and a command that would have waited for ten hours |
| [22 The copy that was left behind](22-the-copy-that-was-left-behind.md) | One of three copies, after some power cuts, and for good |
| [23 The server that came back empty](23-the-server-that-came-back-empty.md) | On every new computer: one server at the first drill, or all four at the first `make start` |
| [24 The website that waited](24-the-website-that-waited.md) | A website that shows no change of any order, as long as one of three servers is missing |
| [25 The clock that ran too fast](25-the-clock-that-ran-too-fast.md) | Ten seconds that take six, and a restore that ends a little earlier than it was told to, without an error |
| [26 Two primaries for a second](26-two-primaries-for-a-second.md) | After some power cuts a second outage, at the moment when the server that had died comes back |
| [27 The wrong one first](27-the-wrong-one-first.md) | No primary, without an end, if one server is behind when the next one dies |
| [28 The drill that passed by luck](28-the-drill-that-passed-by-luck.md) | A website that shows old states for good, after one of three servers had to work alone |
