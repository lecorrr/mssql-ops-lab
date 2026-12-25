"""The list of the backups in the store, read with the operator's key.

The recovery server makes the same list every minute. This one is for the day when it is gone too. What the names of the
files mean is written down once, in the program that runs there, and this loads it.
"""

import importlib.util
from collections.abc import Callable, Iterable
from typing import cast

from opslab import lab, store
from opslab.errors import LabError

PROGRAM = lab.ANSIBLE / "roles" / "recovery" / "files" / "sync_backup_catalog.py"
Describe = Callable[[str, int], dict[str, object] | None]


def _describe() -> Describe:
    spec = importlib.util.spec_from_file_location(PROGRAM.stem, PROGRAM)
    if spec is None or spec.loader is None:
        raise LabError(f"{PROGRAM} cannot be loaded")
    program = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(program)
    return cast(Describe, program.describe)


def describe_all(files: Iterable[store.StoredFile]) -> list[dict[str, object]]:
    """What the names of the files say, in the form that bak.SyncCatalog wants. Without files that are not backups."""
    describe = _describe()
    return [backup for file in files if (backup := describe(file.key, file.size))]


def read() -> list[dict[str, object]]:
    return describe_all(store.files())


def with_full_backup() -> set[object]:
    """The databases that can be brought back at all. Every restore begins with a full backup."""
    return {backup["database"] for backup in read() if backup["kind"] == "full"}
