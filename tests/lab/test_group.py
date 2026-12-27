"""The availability group as an application sees it."""

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import pytest

from opslab import cluster, databases, group, lab, servers, shell, sql
from opslab.errors import LabError


def test_the_listener_leads_to_the_primary() -> None:
    with sql.connect(lab.LISTENER.name, "service") as session:
        assert session.value("SELECT @@SERVERNAME AS name") == group.primary()


def test_reports_go_to_a_secondary() -> None:
    with sql.connect(lab.LISTENER.name, "service", read_only=True) as session:
        server = session.value("SELECT @@SERVERNAME AS name")
        assert server != group.primary()
        with pytest.raises(sql.SqlError, match="read-only") as error:
            session.run("DELETE FROM repair.Part WHERE PartId = 0")
        assert error.value.number == 3906


def test_reports_share_the_secondaries() -> None:
    def server() -> str:
        with sql.connect(lab.LISTENER.name, "service", read_only=True) as session:
            return str(session.value("SELECT @@SERVERNAME AS name"))

    assert {server() for _ in range(4)} == {replica.name for replica in lab.REPLICAS} - {group.primary()}


def test_two_servers_have_every_commit() -> None:
    """With one required secondary a commit waits for a second server, so one of them can burn down."""
    assert group.secondaries_needed() == 1


def test_the_cluster_has_one_check_for_each_role_and_a_secondary_has_it_often() -> None:
    """Every step of a failover waits for a check that is running, so a second one for the same role is in the way.

    And after a failover only its next check brings the other secondary back. Until then nobody can commit.
    """
    answer = shell.on_server(group.primary(), "cibadmin --query --xpath \"//primitive[@id='ag_cluster']/operations\"")
    checks = [dict(re.findall(r'(\w+)="([^"]*)"', each)) for each in re.findall(r"<op [^>]+>", answer)]
    intervals = [(check["role"], check["interval"]) for check in checks if check["name"] == "monitor"]
    assert sorted(intervals) == [("Master", "10s"), ("Slave", "11s")]


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        # By default it asks one server after the other before a promotion if they are busy: 20 seconds, and not 10.
        ("load-threshold", "400%"),
        # With the default it waits for 20 seconds after a power cut before it begins to think.
        ("dc-deadtime", "5s"),
    ],
)
def test_the_cluster_does_not_take_its_time(setting: str, value: str) -> None:
    answer = shell.on_server(group.primary(), f"crm_attribute --name {setting} --query --quiet")
    assert answer.strip() == value


def test_the_cluster_asks_the_servers_only_once_before_a_promotion() -> None:
    """Their answers are numbers in an attribute. If that is written into the cluster's configuration, it is a change,
    and everybody is asked again: ten seconds more in every failover. Which kind it was used to be a matter of luck.
    """
    number = "ag_cluster-sequence-number"
    # The agent does not mind an empty one.
    in_the_configuration = shell.on_server(
        group.primary(),
        f"attrd_updater --name {number} --update '' --private; sleep 1;"
        f" cibadmin --query --scope status | grep --count {number} || true; attrd_updater --name {number} --delete",
    )
    assert in_the_configuration.strip() == "0"


def test_a_server_that_lacks_something_does_not_become_the_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cluster would obey: it stops the primary, and only then does SQL Server refuse to take over."""
    primary = group.primary()
    # The last one, because the first makes the backups, and other tests need them at the same time.
    behind = next(replica.name for replica in reversed(lab.REPLICAS) if replica.name != primary)
    monkeypatch.setattr(cluster, "READY_TIMEOUT_S", 2)
    group.suspend(behind)
    try:
        with pytest.raises(LabError, match=f"Not synchronized after 2 s: service on {behind}, trade on {behind}"):
            cluster.move_primary(behind)
    finally:
        group.resume(behind)
    assert group.primary() == primary
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=60)


def test_a_server_that_is_behind_is_the_last_choice() -> None:
    """The agent gives all secondaries the same points. When the primary was gone the cluster tried the one that was
    behind first, and then there was no primary for good.
    """
    primary = group.primary()
    behind = next(replica.name for replica in reversed(lab.REPLICAS) if replica.name != primary)

    def wait_for_points(points: int) -> None:
        """The next health check gives them, and that is up to 17 seconds away."""
        until = time.monotonic() + 40
        ask = f"attrd_updater --name master-ag_cluster --query --node {behind}"
        while f'value="{points}"' not in (answer := shell.on_server(behind, ask)):
            assert time.monotonic() < until, answer
            time.sleep(1)

    group.suspend(behind)
    try:
        wait_for_points(5)
    finally:
        group.resume(behind)
    group.wait_until_synchronized(lab.GROUP_DATABASES, timeout_s=60)
    wait_for_points(10)


@pytest.mark.parametrize("server", [replica.name for replica in lab.REPLICAS])
def test_the_cluster_starts_after_sql_server(server: str) -> None:
    """It kills a SQL Server that does not answer, and after a power cut that was one on its way up."""
    order = shell.on_server(server, "systemctl show --property After --value pacemaker.service")
    assert "mssql-server.service" in order.split()


@pytest.mark.parametrize("server", [replica.name for replica in lab.REPLICAS])
def test_only_a_server_without_a_primary_closes_its_databases_before_the_cluster_starts(server: str) -> None:
    """After a power cut of all servers it has to. When only the cluster is started again it would be an outage.

    What it does without a primary shows in the drill `blackout`.
    """
    before = "/usr/local/sbin/offline-without-primary.sh"
    assert before in shell.on_server(server, "systemctl show --property ExecStartPre --value pacemaker.service")
    assert shell.on_server(server, before).strip() == "Nothing to do"


def test_a_primary_that_comes_back_does_not_count_beside_the_new_one() -> None:
    """For a second the cluster knows it as what it was. If the agent on the new primary hears two names, it takes that
    one offline, and one power cut is two outages.

    This asks the agent's own question, of a copy of the cluster's state that has an old record and then loses it.
    """
    primary = group.primary()
    back = next(replica.name for replica in lab.REPLICAS if replica.name != primary)
    answers = shell.on_server(
        primary,
        rf"""
        cd "$(mktemp --directory)"
        cibadmin --query >later.xml
        crm_simulate --xml-file later.xml --op-inject ag_cluster_promote_0@{back}=0 --save-output now.xml >/dev/null
        question=$(grep --max-count 1 'local current_master=' /usr/lib/ocf/resource.d/mssql/ag)
        ask() {{ eval "$question"; echo $current_master; }}
        export OCF_RESOURCE_INSTANCE=ag_cluster CIB_file=$PWD/now.xml
        PATH=/usr/sbin:/usr/bin ask
        (sleep 1; mv later.xml now.xml) &
        PATH=$(tr '\0' '\n' </proc/$(pidof pacemaker-execd)/environ | sed --quiet 's/^PATH=//p') ask
        wait
        rm -r "$PWD"
        """,
    )
    at_first, a_second_later = answers.splitlines()
    assert (set(at_first.split()), a_second_later) == ({primary, back}, primary)


@contextmanager
def _in_the_group(name: str) -> Iterator[None]:
    """A new, empty database on the primary. Without a backup the group would not take it."""
    backup = f"/sql/work/{name}.bak"
    with sql.connect(lab.LISTENER.name) as primary:
        try:
            primary.run(f"CREATE DATABASE {name}; ALTER DATABASE {name} SET RECOVERY FULL")
            primary.run(f"BACKUP DATABASE {name} TO DISK = N'{backup}' WITH FORMAT")
            group.add(name)
            yield
        finally:
            databases.remove_group_database(name)
            primary.run(f"EXEC sys.xp_delete_files N'{backup}'")


@pytest.fixture
def newcomer() -> Iterator[str]:
    """A small database that all three replicas have."""
    name = "newcomer_test"
    with _in_the_group(name):
        group.wait_until_synchronized([name], timeout_s=60)
        yield name


def test_a_database_can_leave_the_group_and_is_gone_everywhere(newcomer: str) -> None:
    """Its copies stay open for another 22 seconds. A DROP that does not wait for that gets error 5061."""
    databases.remove_group_database(newcomer)
    for replica in lab.REPLICAS:
        with sql.connect(replica.name) as session:
            assert session.value("SELECT COUNT(*) FROM sys.databases WHERE name = %s", (newcomer,)) == 0


def test_a_copy_that_sql_server_has_given_up_on_is_said_and_can_be_ordered_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Something else with the same name is in the way on one replica. The repair is the one in the runbook."""
    name = "in_the_way_test"
    there = next(replica.name for replica in lab.REPLICAS if replica.name != group.primary())
    with sql.connect(there) as session:
        session.run(f"CREATE DATABASE {name}")
    with _in_the_group(name):
        with monkeypatch.context() as patch:
            patch.setattr(group, "GIVE_UP_AFTER_S", 5)
            with pytest.raises(LabError, match=f"given up on copying {name} on {there}"):
                group.wait_until_synchronized([name], timeout_s=60)
        databases.drop(there, name)
        group.forget_copies(there)
        group.wait_until_synchronized([name], timeout_s=60)


def test_a_server_knows_which_copies_it_has_been_getting_since_its_start() -> None:
    """That is how a copy that is on its way is told from one that a restart has cut off."""
    name = f"copy_test_{uuid4().hex[:8]}"  # what a server knows about a name stays until its next start
    there = next(replica.name for replica in lab.REPLICAS if replica.name != group.primary())
    assert group.nobody_makes(name, there, has_failed=False), "it has never heard of it"
    with _in_the_group(name):
        assert not group.nobody_makes(name, there, has_failed=True), "it has it"
        with sql.connect(there) as session:
            session.run(f"ALTER DATABASE [{name}] SET HADR OFF")
            session.run(f"DROP DATABASE [{name}]")
        assert not group.nobody_makes(name, there, has_failed=False), "it remembers getting it"


@pytest.fixture
def alone() -> Iterator[str]:
    """A replica that has the note of `recover alone` on its disk. Everything else about it is as usual."""
    server = lab.REPLICAS[0].name
    shell.on_server(server, f"touch {servers.ALONE}")
    yield server
    shell.on_server(server, f"rm {servers.ALONE}")


def test_nobody_starts_the_others_while_one_replica_works_alone(alone: str) -> None:
    """Two that come back are a majority. They would elect a primary with old data and take the same address."""
    with pytest.raises(LabError, match=f"recover three {alone}"):
        servers.start([lab.REPLICAS[1].name])
    servers.start([alone, lab.RECOVERY.name])
