# 10 The false alarm about logins

The alert that the replicas have different logins went off, and **all logins were the same**.

## What happened

Logins are not part of an availability group. If a login is missing on a secondary, nobody notices until that server is
the primary and the application cannot connect. So the lab compares logins, roles and permissions of all replicas by a
checksum. After the group had been built anew the checksums differed.

## Why

One permission belongs to the availability group itself, and `sys.server_permissions` names the group by a number. Each
server gives out these numbers on its own: 65536 on one, 65537 on the other. Permissions for a group that no longer
exists also stay in the list. The checksum had been made of numbers, and numbers that mean something on one server only.

## What has changed

- The checksum is made of names, and permissions for things that are gone do not count.
- `test_the_checksum_goes_by_names_and_not_by_the_numbers_of_one_server` drops a login and makes it again. Its number is
  another one then, and the checksum has to stay the same. It failed before the change.
- `test_one_more_login_changes_the_checksum` makes sure that a real difference still counts.
- An alert that is wrong once is believed a little less the next time. That is why a false alarm is a fault to repair.
