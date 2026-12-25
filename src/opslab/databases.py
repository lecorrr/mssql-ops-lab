"""Creates the databases and brings their structure up to date with Flyway."""

import os
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from opslab import group, lab, shell, sql, vault
from opslab.errors import LabError

FOLDER = lab.ROOT / "db"
TOOLBOX = "dba"
# A secondary needs 22 seconds to let go of a database that has left the group. Measured, and always the same.
LETTING_GO_S = 120


def everywhere[T](work: Callable[[str], T], servers: Iterable[lab.Machine]) -> dict[str, T]:
    """Does the same on several servers at once. If one fails the others still finish, and then the error is raised."""
    names = [server.name for server in servers]
    with ThreadPoolExecutor() as pool:
        running = {name: pool.submit(work, name) for name in names}
    failed = {name: error for name, future in running.items() if (error := future.exception())}
    if failed:
        raise LabError("\n".join(f"{name}: {error}" for name, error in failed.items()))
    return {name: future.result() for name, future in running.items()}


def migrate(server: str, database: str) -> str:
    """Applies the files of db/<database> that this database does not have yet. Returns the version it is at."""
    trust = f"trustStore=/flyway/ca.p12;trustStoreType=PKCS12;trustStorePassword={vault.TRUST_STORE_PASSWORD}"
    url = f"jdbc:sqlserver://{server}:{lab.SQL_PORT};databaseName={database};encrypt=true;{trust}"
    folders = [f"filesystem:/db/{database}/{part}" for part in ("migrations", "programmable")]
    settings = {
        "FLYWAY_URL": url,
        "FLYWAY_LOCATIONS": ",".join(folders),
        "FLYWAY_PASSWORD": vault.password(sql.ADMINISTRATOR),
    }
    names = [argument for name in settings for argument in ("-e", name)]
    command = ["docker", "compose", "run", "--rm", "--no-deps", "-T", *names, "migrate"]
    try:
        output = shell.run(command, env={**os.environ, **settings}, timeout_s=600)
    except shell.CommandError as error:
        raise LabError(f"The migration of {database} failed.\n{_essence(error.output)}") from error
    if "Successfully applied" not in output and "is up to date" not in output:
        raise LabError(f"Flyway said neither that it changed {database} nor that it is up to date:\n{output}")
    return next((line for line in reversed(output.splitlines()) if "version" in line), "").strip()


def _essence(output: str) -> str:
    """Flyway repeats the whole statement. What matters is where it was and what SQL Server answered."""
    wanted = ("Migration ", "SQL State", "Error Code", "Message", "Location", "Line", "ERROR")
    lines = [line.strip() for line in output.splitlines() if line.strip().startswith(wanted)]
    return "\n".join(lines) or output[-1500:]


def deploy_toolbox(server: str) -> list[str]:
    """The dba database, the settings of the server and SQL Server Agent's jobs. Returns what was changed."""
    with sql.connect(server) as session:
        session.script(FOLDER / "create" / f"{TOOLBOX}.sql")
    migrate(server, TOOLBOX)
    with sql.connect(server, TOOLBOX) as session:
        session.run("EXEC cfg.Apply")
        session.run("EXEC ops.EnsureJobs")
        return [message for message in session.messages if message.startswith("changed: ")]


def create(server: str, database: str) -> None:
    """Runs db/create/<database>.sql, which creates it if it is missing, and gives it the settings that all have."""
    with sql.connect(server) as session:
        session.script(FOLDER / "create" / f"{database}.sql")
    with sql.connect(server, TOOLBOX) as session:
        session.run("EXEC cfg.Apply")


def deploy_group_database(database: str) -> None:
    """Creates or updates a database on the primary, and has the group copy it to the other replicas."""
    primary = lab.LISTENER.name
    create(primary, database)
    migrate(primary, database)
    if not group.has(database):
        with sql.connect(primary, TOOLBOX, timeout_s=3600) as session:
            session.run("EXEC bak.BackupDatabases @Type = 'FULL', @DatabaseName = %s, @StartChain = 1", (database,))
        group.add(database)
    group.wait_until_synchronized([database])


def remove_group_database(database: str) -> None:
    """Takes a database out of the group and drops it on every replica. Its backups stay in the store."""
    if group.has(database):
        group.remove(database)
    everywhere(lambda server: drop(server, database), lab.REPLICAS)


def drop(server: str, database: str) -> None:
    """Drops it if it is there, whoever is in it. One that belongs to the group has to leave that first."""
    query = "SELECT state_desc AS state, IIF(replica_id IS NULL, 0, 1) AS in_group FROM sys.databases WHERE name = %s"
    deadline = time.monotonic() + LETTING_GO_S
    with sql.connect(server) as session:
        while (found := session.rows(query, (database,))) and found[0]["in_group"]:
            if time.monotonic() > deadline:
                raise LabError(f"{server} still counts {database} as part of the group after {LETTING_GO_S} s")
            time.sleep(0.5)
        if found and found[0]["state"] == "ONLINE":
            session.run(f"ALTER DATABASE [{database}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
        if found:
            session.run(f"DROP DATABASE [{database}]")
