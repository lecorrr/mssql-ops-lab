"""Tests against the running lab: `make up`, then `make test-lab`. They leave the data as they found it, or say so."""

import os
from collections.abc import Iterator

import pytest

from opslab import lab, sql
from opslab.errors import LabError

# Files run beside each other, and the tests of one file one after the other. Some files are like one:
TOGETHER = {
    # One changes a setting to see whether it is noticed, and the other expects that every setting is right.
    "test_maintenance": "settings",
    "test_monitoring": "settings",
    # One has databases copied to a replica, and a command in the runbooks ends every copy.
    "test_group": "copies",
    "test_runbooks": "copies",
    # One makes the publication anew, and the other drops a copy of the published database.
    "test_backups": "publication",
    "test_replication": "publication",
    # One keeps a sale open for as long as a load takes, and in the other the cashiers of the same shop sell.
    "test_trade": "sales",
    "test_warehouse": "sales",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        item.add_marker(pytest.mark.xdist_group(TOGETHER.get(item.path.stem, item.path.stem)))


@pytest.fixture(scope="session", autouse=True)
def _the_lab_is_up() -> None:
    try:
        with sql.connect(lab.LISTENER.name, login_timeout_s=5) as session:
            session.value("SELECT 1")
    except LabError as error:
        if os.environ.get("CI"):
            pytest.fail(f"The lab does not answer, and in the pipeline it has to: {error}")
        pytest.skip(f"The lab is not running (make up): {error}")


@pytest.fixture
def toolbox() -> Iterator[sql.Session]:
    """The dba database of the recovery server."""
    with sql.connect(lab.RECOVERY.name, "dba") as session:
        yield session


@pytest.fixture
def service() -> Iterator[sql.Session]:
    """The service centre's database, as its program sees it."""
    with sql.connect(lab.LISTENER.name, "service", user="service_app") as session:
        yield session


@pytest.fixture
def service_admin() -> Iterator[sql.Session]:
    with sql.connect(lab.LISTENER.name, "service") as session:
        yield session
