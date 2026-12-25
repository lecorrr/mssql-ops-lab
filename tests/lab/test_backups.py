"""Backups and restores, from the primary's data to a copy on another server, through the real store."""

import datetime as dt
import io
import time
import uuid

import pytest
from minio.commonconfig import COMPLIANCE
from minio.error import S3Error
from minio.retention import Retention

from opslab import store


def test_a_bucket_with_a_locked_file_in_it_cannot_be_deleted() -> None:
    """Otherwise the lock on each file would be worth nothing against somebody with the operator's key."""
    operator, bucket = store.client(), f"test-{uuid.uuid4().hex[:12]}"
    until = dt.datetime.now(tz=dt.UTC) + dt.timedelta(seconds=4)
    operator.make_bucket(bucket, object_lock=True)
    file = operator.put_object(bucket, "a", io.BytesIO(b"x"), length=1, retention=Retention(COMPLIANCE, until))
    with pytest.raises(S3Error, match="BucketNotEmpty"):
        operator.remove_bucket(bucket)
    time.sleep(4)
    operator.remove_object(bucket, "a", version_id=file.version_id)
    operator.remove_bucket(bucket)
