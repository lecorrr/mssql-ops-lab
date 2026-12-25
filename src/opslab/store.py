"""The store that the backups go to, seen from the outside.

SQL Server writes into the bucket with a key that cannot do much. This is the operator's side: it makes the bucket,
locks it and lists what is in it, which is all there is to start from when every server is gone.
"""

import contextlib
import datetime as dt
import json
from collections.abc import Iterator
from dataclasses import dataclass

import urllib3
from minio import Minio
from minio.commonconfig import COMPLIANCE
from minio.error import MinioException, S3Error
from minio.objectlockconfig import DAYS, ObjectLockConfig

from opslab import lab, shell, vault
from opslab.errors import LabError

# Nobody can delete a backup before this, not even the operator. The lock is measured in days, and one is enough to
# show it. A company would take as long as it keeps its backups.
LOCK_DAYS = 1

# Whoever gets into one of the servers gets SQL Server's key to the store with it. That key can add files and read
# them. The store matches the user by this form of its name only, and ignores any other without a word.
SERVERS_ONLY_ADD = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Deny",
            "Principal": {"AWS": ["arn:aws:iam::000000000000:user/sqlserver"]},
            "Action": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
            "Resource": [f"arn:aws:s3:::{lab.BUCKET}/*"],
        }
    ],
}


@dataclass(frozen=True)
class StoredFile:
    key: str
    size: int
    modified: dt.datetime
    version: str


def start() -> None:
    """Before the servers, because they write their backups into it."""
    shell.show(["docker", "compose", "up", "--detach", "--wait", "--quiet-pull", lab.STORE.name])


def client(user: str = "operator") -> Minio:
    keys = vault.load()["store"][user]
    return Minio(
        endpoint=f"{lab.STORE.address}:{lab.S3_PORT}",
        access_key=keys["access_key"],
        secret_key=keys["secret_key"],
        region="us-east-1",
        # A manager of its own, because the default one would go through a proxy if the computer has one.
        http_client=urllib3.PoolManager(ca_certs=str(lab.SECRETS / "pki" / "ca.crt"), timeout=20, retries=3),
    )


@contextlib.contextmanager
def _errors_in_words() -> Iterator[None]:
    try:
        yield
    except (MinioException, urllib3.exceptions.HTTPError) as error:
        raise LabError(f"The store at {lab.STORE.address} has not done it: {error}") from error


@_errors_in_words()
def prepare() -> bool:
    """Creates the bucket with its lock. Returns False if it was there. A lock cannot be added to a bucket later."""
    store = client()
    created = not store.bucket_exists(bucket_name=lab.BUCKET)
    if created:
        store.make_bucket(bucket_name=lab.BUCKET, object_lock=True)
    store.set_object_lock_config(bucket_name=lab.BUCKET, config=ObjectLockConfig(COMPLIANCE, LOCK_DAYS, DAYS))
    store.set_bucket_policy(bucket_name=lab.BUCKET, policy=json.dumps(SERVERS_ONLY_ADD))
    return created


def files(prefix: str = "", *, with_hidden: bool = False) -> Iterator[StoredFile]:
    """Every file with its version, because only a file whose version is named can be deleted for good.

    A deleted file whose version was not named is hidden: it is not listed any more, and still takes its room.
    """
    with _errors_in_words():
        for item in client().list_objects(bucket_name=lab.BUCKET, prefix=prefix, recursive=True, include_version=True):
            if item.is_delete_marker or not (item.object_name and item.last_modified and item.version_id):
                continue
            if with_hidden or item.is_latest == "true":
                yield StoredFile(item.object_name, item.size or 0, item.last_modified, item.version_id)


@_errors_in_words()
def read(key: str, size: int) -> bytes:
    """The first bytes of a file."""
    response = client().get_object(bucket_name=lab.BUCKET, object_name=key, length=size)
    try:
        return bytes(response.read())
    finally:
        response.close()
        response.release_conn()


@_errors_in_words()
def try_to_delete(user: str, file: StoredFile, *, for_good: bool) -> bool:
    """Returns False if the store refuses. Without for_good the file is only hidden."""
    try:
        client(user).remove_object(
            bucket_name=lab.BUCKET, object_name=file.key, version_id=file.version if for_good else None
        )
    except S3Error as error:
        if error.code == "AccessDenied":
            return False
        raise
    return True


def give_room_back() -> None:
    """The store packs many files into one large one, and a deleted file leaves a hole in it. The large ones that are a
    third holes are written anew every quarter of an hour. Somebody whose disk is full does not want to wait for that.
    """
    orders = "lock\nvolume.vacuum\nunlock\n"
    shell.compose("exec", "-T", lab.STORE.name, "weed", "shell", "-master=127.0.0.1:9333", stdin=orders, timeout_s=1800)
