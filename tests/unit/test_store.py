"""What the store of the backups says when it cannot do something, without one."""

from types import SimpleNamespace

import pytest
import urllib3
from minio.error import MinioException

from opslab import store
from opslab.errors import LabError


@pytest.mark.parametrize("error", [urllib3.exceptions.HTTPError("no route"), MinioException("no route")])
def test_a_store_that_does_not_answer_is_no_traceback(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def fail(**_: object) -> None:
        raise error

    monkeypatch.setattr(store, "client", lambda: SimpleNamespace(list_objects=fail, bucket_exists=fail))
    with pytest.raises(LabError, match=r"The store at [\d.]+ has not done it: no route"):
        list(store.files())
    with pytest.raises(LabError, match="no route"):
        store.prepare()
