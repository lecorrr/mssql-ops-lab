#!/usr/bin/python3
"""Tells the recovery server which backups there are, by asking the store that has them.

The servers that make the backups are not asked. On the day this is needed they may not be there any more.
Runs every minute from a systemd timer. It uses nothing but Python itself, because this server has no way to the
internet to install anything from.
"""

import datetime as dt
import hashlib
import hmac
import json
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from xml.etree import ElementTree

CONFIG = Path("/etc/mssql-ops-lab/backup_catalog.json")
NAMESPACE = "{http://s3.amazonaws.com/doc/2006-03-01/}"
EMPTY = hashlib.sha256(b"").hexdigest()
# As bak.BackupDatabases names them: trade/20261224/trade_log_20261224T010203456_sql2.trn
NAME = re.compile(
    r"(?P<database>[^/]+)/\d{8}/(?P=database)_(?P<kind>full|log)_(?P<started>\d{8}T\d{9})_(?P<server>[^/_]+)\.(?:bak|trn)"
)


def signed_headers(config: "dict[str, str]", path: str, query: str, now: dt.datetime) -> "dict[str, str]":
    """The signature that S3 wants, version 4, for a GET without a body."""
    host, key, secret = config["host"], config["access_key"], config["secret_key"]
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    names = "host;x-amz-content-sha256;x-amz-date"
    request = "\n".join(
        ["GET", path, query, f"host:{host}", f"x-amz-content-sha256:{EMPTY}", f"x-amz-date:{stamp}", "", names, EMPTY]
    )
    scope = f"{day}/us-east-1/s3/aws4_request"
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()])
    digest = f"AWS4{secret}".encode()
    for part in (day, "us-east-1", "s3", "aws4_request"):
        digest = hmac.new(digest, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(digest, text.encode(), hashlib.sha256).hexdigest()
    return {
        "x-amz-date": stamp,
        "x-amz-content-sha256": EMPTY,
        "Authorization": f"AWS4-HMAC-SHA256 Credential={key}/{scope}, SignedHeaders={names}, Signature={signature}",
    }


def page(config: "dict[str, str]", token: "str | None") -> "tuple[list[tuple[str, int]], str | None]":
    """Up to a thousand names and sizes, and the token for the next page."""
    parameters = {"list-type": "2"}
    if token:
        parameters["continuation-token"] = token
    # The signature wants the parameters in order and encoded in exactly this way.
    query = "&".join(f"{name}={urllib.parse.quote(parameters[name], safe='')}" for name in sorted(parameters))
    path = f"/{config['bucket']}"
    # Python 3.10 is what this server has, and it does not know datetime.UTC yet.
    headers = signed_headers(config, path, query, dt.datetime.now(tz=dt.timezone.utc))  # noqa: UP017
    request = urllib.request.Request(f"https://{config['host']}{path}?{query}", headers=headers)
    # No proxy: the store is on this network, and a proxy would not find it.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context())
    )
    with opener.open(request, timeout=20) as response:
        root = ElementTree.fromstring(response.read())  # noqa: S314 - from the lab's own store, over TLS
    files = [
        (item.findtext(f"{NAMESPACE}Key", ""), int(item.findtext(f"{NAMESPACE}Size", "0")))
        for item in root.iter(f"{NAMESPACE}Contents")
    ]
    return files, root.findtext(f"{NAMESPACE}NextContinuationToken")


def describe(key: str, size: int) -> "dict[str, object] | None":
    """What the file's name says, or None if it is not one of ours. An empty file is one that was never finished."""
    match = NAME.fullmatch(key)
    if not match or size == 0:
        return None
    try:
        started = dt.datetime.strptime(match["started"] + "000", "%Y%m%dT%H%M%S%f")  # noqa: DTZ007 - it is in UTC
    except ValueError:
        return None
    return {
        "key": key,
        "size": size,
        "database": match["database"],
        "kind": match["kind"],
        "server": match["server"],
        "started": started.isoformat(timespec="milliseconds"),
    }


def statement(files: "list[dict[str, object]]") -> str:
    """One file to a line, because sqlcmd does not take lines of any length."""
    text = ",\n".join(json.dumps(file) for file in files).replace("'", "''")
    return f"EXEC bak.SyncCatalog @Files = N'[\n{text}\n]';\nGO\n"


def main() -> int:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    listed, token = page(config, None)
    while token:
        more, token = page(config, token)
        listed += more
    files = [described for key, size in listed if (described := describe(key, size))]
    # -x: a '$(' in a name is a '$(' and not a variable.
    command = ["/opt/mssql-tools18/bin/sqlcmd", "-b", "-x", "-I", "-S", "localhost", "-U", "backup_catalog"]
    result = subprocess.run(
        [*command, "-d", "dba", "-i", "/dev/stdin"],
        input=statement(files), env={"SQLCMDPASSWORD": config["sql_password"]},
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    if result.returncode != 0:
        print(result.stdout + result.stderr, file=sys.stderr)
        return 1
    print(f"{len(files)} backups, {len(listed) - len(files)} other files")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, urllib.error.URLError, ElementTree.ParseError, KeyError, json.JSONDecodeError) as failure:
        print(f"The list of backups was not updated: {failure!r}", file=sys.stderr)
        sys.exit(1)
