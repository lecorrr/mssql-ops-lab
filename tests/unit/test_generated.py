"""Some files are written by this package. A change that somebody makes by hand is lost with `make generate`."""

from opslab import ssis


def test_a_package_is_the_same_every_time() -> None:
    """Its identities come from the names in it. Chance would make every build look like a change."""
    assert ssis.build() == ssis.build()


def test_no_password_is_in_a_package() -> None:
    for name, content in ssis.build().items():
        assert "Password=" not in content or "{{" in content.split("Password=")[1][:4], name
