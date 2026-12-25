"""The playbook brings a server into its state and then leaves it alone."""

from opslab import install


def test_a_second_run_finds_nothing_to_do() -> None:
    """Whatever it corrects needlessly asks for a restart of SQL Server, on every server, every time."""
    assert install.run() == []
