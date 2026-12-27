# Changelog

## 0.1.0 (2026-12-28)

The first version.

- Three servers in an availability group with Pacemaker, a fourth one for reports, restores and the warehouse, all of
  them installed by Ansible from Microsoft's packages.
- A trade system with the tables of a 1C database, a service centre's database, and cashiers who sell while things
  break.
- Encrypted backups in an S3 store that locks them, a copy that stays half an hour behind, and a restore drill every
  week.
- Replication to a website that survives a failover, and a warehouse that Integration Services fills.
- Monitoring with 32 alerts, each with a test and a page.
- Thirteen drills that break or change something while people work, five slow queries with their repair, and a
  comparison of what is done with a small and with a large database.
- `make stop` gives the memory back, `make purge` the disk too.
