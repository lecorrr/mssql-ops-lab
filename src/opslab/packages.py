"""Fetches Microsoft's packages once and refuses a file that is not exactly the one that was locked.

A download that ends without an error proves little: a redirect that is not followed leaves an empty file and the
same exit code. So the checksum decides.
"""

import gzip
import hashlib
import json
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from opslab import lab
from opslab.errors import LabError

LOCK = lab.ROOT / "infra" / "packages.json"
CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    url: str
    sha256: str

    @property
    def file_name(self) -> str:
        return self.url.rsplit("/", 1)[1]


def locked(lock: Path = LOCK) -> list[Package]:
    content = json.loads(lock.read_text(encoding="utf-8"))
    base = content["repository"]
    return [
        Package(item["name"], item["version"], item.get("url") or f"{base}/{item['path']}", item["sha256"])
        for item in content["files"]
    ]


def engine_builds(lock: Path = LOCK) -> dict[str, str]:
    """The builds of SQL Server that are known here, the oldest first: what new servers get, and its update."""
    return dict(json.loads(lock.read_text(encoding="utf-8"))["engine"])


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def fetch(package: Package, folder: Path) -> bool:
    """Returns True if the file was downloaded and False if a good copy was there already."""
    target = folder / package.file_name
    if target.exists() and checksum(target) == package.sha256:
        return False
    partial = target.with_name(target.name + ".part")
    try:
        with urllib.request.urlopen(package.url, timeout=60) as response, partial.open("wb") as file:  # noqa: S310
            shutil.copyfileobj(response, file, CHUNK)
    except OSError as error:
        raise LabError(f"Could not download {package.url}: {error}") from error
    found = checksum(partial)
    if found != package.sha256:
        size = partial.stat().st_size
        partial.unlink()
        raise LabError(
            f"{package.file_name}: the checksum does not match infra/packages.json ({size:,} bytes, sha256 {found}). "
            "The file was not kept."
        )
    partial.replace(target)
    return True


def fetch_all(folder: Path = lab.PACKAGES) -> list[tuple[Package, bool]]:
    """Checks every package, and says which of them it had to download."""
    folder.mkdir(exist_ok=True)
    packages = locked()
    with ThreadPoolExecutor(max_workers=4) as pool:
        downloaded = list(pool.map(lambda package: fetch(package, folder), packages))
    unpack(folder)
    return list(zip(packages, downloaded, strict=True))


def fetch_missing(folder: Path = lab.PACKAGES) -> None:
    """For whoever is about to install something. A file has its name only since its checksum was right."""
    if not all((folder / package.file_name).exists() for package in locked()):
        fetch_all(folder)


def unpack(folder: Path) -> None:
    """The cluster exporter comes as one compressed program and not as a package."""
    for archive in folder.glob("*.gz"):
        program = archive.with_suffix("")
        if not program.exists() or program.stat().st_mtime < archive.stat().st_mtime:
            with gzip.open(archive, "rb") as source, program.open("wb") as target:
                shutil.copyfileobj(source, target)
            program.chmod(0o755)
