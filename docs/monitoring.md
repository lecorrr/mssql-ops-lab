# Monitoring

Who notices when something breaks at night, and what does the mail say?

```
  sql1 … sql4 ──► sql_exporter ──► Prometheus ──► Alertmanager ──► mail (mailpit)
  sql1 … sql3 ──► ha_cluster_exporter ──┘ │
                                          └──► Grafana
```

- **Prometheus** asks every 15 seconds and keeps the numbers. The rules for all alerts are in
  `monitoring/prometheus/rules/alerts.yml`.
- **sql_exporter** turns queries into numbers. They are in `monitoring/sql_exporter/`, one file for each subject. Most
  of them read a view of the schema `mon`, so the same question can be asked by hand.
- **Alertmanager** sends one mail about one problem, and another one when it is over. Mailpit catches the mails and
  shows them at <http://10.77.0.44:8025>. Nothing leaves this computer.
- **Grafana** at <http://10.77.0.40:3000> has three dashboards, and nobody has to log in to look.

## What is worth an alert

An alert that nobody has to act on teaches everybody to ignore the next one. So each one has to answer two questions:
what goes wrong if nobody does anything, and what is the first step? The first step is in the mail, together with the
page that goes on from there. A test fails if an alert has no page, or a page names an alert that does not exist.

- **"Critical"** means that people cannot work, or that work is being lost, or soon will be. It would ring somebody's
  telephone. "Warning" waits until the morning.
- **Limits come from the promise.** The alert for backups does not say "older than ten minutes". It compares the age of
  the newest file with what `bak.Policy` allows for that database. Who changes the promise changes the alert.
- **A job that does not run is as bad as one that fails.** For each job the age of its last success is watched, not only
  its last error. A server on which the Agent stands still sends no errors at all.
- **Silence is an alert.** If the exporter does not answer, or the group's numbers are gone, there is one for that:
  `MonitoringBlind`, `GroupSilent`. And silence is not the end of another one: `NoPrimary` goes on for minutes when
  nobody answers any more. By then `GroupSilent` has taken over. A replica that has no copy of a database at all says
  nothing about it either, so it is the primary that is asked about all of them.
- **What people notice, added up.** `NoPrimary` counts the seconds of the last five minutes in which nobody could
  confirm a sale, whatever the reason. It used to wait for 90 seconds in a row, and [a primary that came and
  went](postmortems/20-the-cancelled-check.md) kept it silent for four minutes.
- **Processor load is not an alert.** A busy server is not a problem. Somebody who waits is: `Blocked`,
  `NoMemoryForQueries`, `SlowDisk`.

Every alert has a test. Each one begins with a lab in which all is well and changes one thing, and then exactly the
right alert has to fire and no other. So the same tests also show what must *not* wake anybody: a restart, a failover
that went well, a new server that fills its disk for the first time. They run without any server, with Prometheus' own
`promtool`.

## Three dashboards

| Dashboard | Question |
|---|---|
| Overview | Is everything all right, and who is the primary? |
| What keeps a server busy | What does it wait for? Which files are busy, does anybody wait for a lock? |
| Could we get everything back? | How old are the backups, did the last restore work, how far behind is the delayed copy? |

They are made by `src/opslab/dashboards.py`, because some rules hold for all of them: a server has the same colour on
each panel, the colours can be told apart by people who are colour-blind, no panel has two axes, and a number only turns
red if there is an alert for it.

## Its own login

`monitoring` sees the state of the servers and the views that were made for it. It has no user in `trade` and in
`service`, so whoever takes over the monitoring does not get the customers with it. The texts of the queries that are
running are visible to it, and a program that writes a customer's name into the text of a query gives it away there. One
more reason for parameters.

## What it cannot do

- **It runs on the same computer** as everything that it watches. If that one is off, nobody sends a mail. In a company
  a second, very small monitoring in another place would wait for a sign of life from this one.
- **Somebody has to read the mails.** For Telegram, Alertmanager needs a receiver with `telegram_configs`, a bot's token
  and the chat's number. That is not set up here, because a token does not belong in a repository.
- It keeps 30 days, or one gigabyte. How the server did last year is not in here.
