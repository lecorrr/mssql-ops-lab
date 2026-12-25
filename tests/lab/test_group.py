"""The availability group as an application sees it."""

from opslab import group, lab, sql


def test_the_listener_leads_to_the_primary() -> None:
    with sql.connect(lab.LISTENER.name, "service") as session:
        assert session.value("SELECT @@SERVERNAME AS name") == group.primary()


def test_two_servers_have_every_commit() -> None:
    """With one required secondary a commit waits for a second server, so one of them can burn down."""
    assert group.secondaries_needed() == 1
