# 16 The check that left its helper behind

Every two seconds the lab asked its backup store whether it is well. **After 18 hours that would have stopped the whole
computer**, and not only the lab: no program could have been started any more.

## What happened

Nothing, because it was found after three hours. By then there were 4,850 dead processes on the computer, all with the
name `ssl_client`, and 30 more with every minute. The computer on which this was built has 32,768 numbers for processes.
When they are used up, nobody gets a new one. Many newer systems have four million, and there it takes three months.

## Why

A process that has ended keeps its number until its parent has asked how it ended. The check was `wget`, and the small
`wget` of BusyBox starts a second program for an encrypted connection and does not wait for its end. Its orphans go to
process number 1 of the container. On an ordinary system that is a program whose task is to collect them. Here it was
the store, which knows nothing about it.

## How it was noticed

By chance. The question was how much memory each container has left, and `docker stats` also shows the number of
processes: 4,850 for the store, and about ten for each small program beside it. Nothing else pointed to it. The store
was healthy, every check said so, and that was the problem.

## What has changed

- The check is made with `curl`, which speaks TLS itself and starts nobody.
- While a container starts it is asked every two seconds, and after that twice a minute.
- `test_nobody_leaves_dead_processes_behind` looks into every container. It failed before the change, with 4,899 of
  them.
- There is no alert for this. The monitoring watches SQL Server and its servers, and not the computer below them.
