"""The availability group as an application sees it."""

import pytest

from opslab import group, lab, shell, sql


def test_the_listener_leads_to_the_primary() -> None:
    with sql.connect(lab.LISTENER.name, "service") as session:
        assert session.value("SELECT @@SERVERNAME AS name") == group.primary()


def test_two_servers_have_every_commit() -> None:
    """With one required secondary a commit waits for a second server, so one of them can burn down."""
    assert group.secondaries_needed() == 1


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
