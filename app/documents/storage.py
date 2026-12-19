"""Document files on local disk. A file is published once under its final name and never
rewritten: write to <root>/.tmp, fsync, re-hash what is on disk, then hard-link it to the final
name. Unlike rename, link refuses a name that already exists, so publishing can never replace a
file. Then the temporary name is dropped and the directories are fsynced."""

import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

TMP = ".tmp"
CHUNK = 1 << 16


@dataclass(frozen=True)
class Published:
    path: str  # relative to the documents root
    sha256: str
    size_bytes: int


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def file_sha256(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _link(source: Path, target: Path) -> None:
    os.link(source, target)  # FileExistsError if target exists: never overwrite


def publish(root: Path, relative: str, content: bytes) -> Published:
    final = root / relative
    tmp_dir = root / TMP
    tmp_dir.mkdir(parents=True, exist_ok=True)
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.tmp"
    try:
        with tmp.open("xb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        sha256, size = file_sha256(tmp)
        if sha256 != sha256_bytes(content) or size != len(content):
            raise OSError(f"{tmp} does not hold what was written")
        _link(tmp, final)
        _fsync_dir(final.parent)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    # A crash (not an exception) leaves the temporary file; the reconciler removes old ones.
    tmp.unlink()
    _fsync_dir(tmp_dir)
    return Published(relative, sha256, size)
