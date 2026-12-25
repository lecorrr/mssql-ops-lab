# 01 A changed timeout

A timeout of the cluster's health check was changed while cashiers were selling. Nobody could sell for **75 seconds**.

## What happened

The health check of the primary was to get 30 seconds instead of 60, so that a hung server is noticed earlier. That is
one command, `pcs resource update`, and it was typed on the running cluster. Pacemaker stopped the availability group on
all three servers and started it again.

## Why

Pacemaker compares the settings of a resource with those that it was started with. If they differ, the resource has to
be started again, and to Pacemaker the whole availability group is one resource. It is documented, and it is easy to
forget, because the command itself says nothing and comes back at once.

## How it was noticed

The cashiers were running, and their report shows every pause. Without them it would have looked like a success.

## What has changed

- `cluster.change()` puts the cluster into maintenance mode, changes the setting, has the cluster look at everything
  afresh, waits, and only then lets it take over again. The same change with sales on: 887 sales, and the longest pause
  between two of them was **0.15 seconds**.
- Ansible makes the cluster's resources once and never touches them again. Running the playbook cannot cause this.
- The page [change-the-cluster](../runbooks/change-the-cluster.md) says how, and the alert `MaintenanceModeLeftOn` goes
  off if somebody forgets to end it.
