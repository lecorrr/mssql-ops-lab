"""Starts what the timers and jobs otherwise do by themselves, for whoever does not want to wait for them."""

from opslab import databases, lab, shell, sql


def back_up(kind: str, database: str) -> str:
    """Makes a backup on the replica that is preferred for it, and returns that replica's name."""

    def on(server: str) -> bool:
        with sql.connect(server, databases.TOOLBOX, timeout_s=3600) as session:
            if not session.value("SELECT CONVERT(int, sys.fn_hadr_backup_is_preferred_replica(%s))", (database,)):
                return False
            session.run("EXEC bak.BackupDatabases @Type = %s, @DatabaseName = %s", (kind, database))
            return True

    did = [server for server, done in databases.everywhere(on, lab.REPLICAS).items() if done]
    return ", ".join(did)


def back_up_everything() -> None:
    """A full backup of every database on every server, for a lab that is new. After that the jobs do it."""

    def on(server: str) -> None:
        with sql.connect(server, databases.TOOLBOX, timeout_s=3600) as session:
            session.run("EXEC bak.BackupDatabases @Type = 'FULL'")

    databases.everywhere(on, lab.SERVERS)
    refresh_catalog()


def too_old() -> list[str]:
    """The kinds of backups whose newest one is older than bak.Policy allows, as the store itself says."""
    query = "SELECT DatabaseName AS name, BackupType AS kind FROM mon.NewestBackup WHERE AgeS > AllowedS"
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
        return [f"{row['name']} ({row['kind']})" for row in session.rows(query)]


def delayed_copies_missing() -> list[str]:
    """The databases that should have a copy on the recovery server that stays behind, and have none."""
    query = (
        "SELECT P.DatabaseName AS name FROM bak.Policy AS P LEFT JOIN bak.Copy AS C"
        " ON C.SourceName = P.DatabaseName AND C.Purpose = 'delayed' AND C.ReachedAt IS NOT NULL"
        " WHERE P.DelayMin IS NOT NULL AND C.CopyName IS NULL ORDER BY P.DatabaseName"
    )
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX) as session:
        return [row["name"] for row in session.rows(query)]


def roll_delayed_copies() -> None:
    """Brings them as far as they should be, and makes those that are missing."""
    refresh_catalog()
    with sql.connect(lab.RECOVERY.name, databases.TOOLBOX, timeout_s=36_000) as session:
        session.run("EXEC bak.RollDelayedCopies")


def refresh_catalog() -> None:
    """Has the recovery server read the store's list now. Its timer does this every minute."""
    shell.on_server(lab.RECOVERY.name, f"systemctl start {lab.CATALOG_SERVICE}", timeout_s=200)


def start_new_chain(database: str) -> None:
    """A full backup and a log backup after it. What a hole in the chain calls for."""
    back_up("FULL", database)
    back_up("LOG", database)
    refresh_catalog()
