"""The availability group as an application sees it."""

import re

import pytest

from opslab import group, lab, shell, sql


def test_the_listener_leads_to_the_primary() -> None:
    with sql.connect(lab.LISTENER.name, "service") as session:
        assert session.value("SELECT @@SERVERNAME AS name") == group.primary()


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


@pytest.mark.parametrize("server", [replica.name for replica in lab.REPLICAS])
def test_the_cluster_starts_after_sql_server(server: str) -> None:
    """It kills a SQL Server that does not answer, and after a power cut that was one on its way up."""
    order = shell.on_server(server, "systemctl show --property After --value pacemaker.service")
    assert "mssql-server.service" in order.split()
