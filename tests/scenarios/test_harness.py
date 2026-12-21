"""The demo harness's disk-fault helper damages the named document's file, never another one."""

import hashlib
from pathlib import Path

from scripts.demo.harness import damage_file


def test_damage_file_targets_the_named_document_even_when_another_has_the_same_bytes(
    tmp_path: Path,
) -> None:
    # Rendering is deterministic, so two trips with the same name and version produce
    # byte-identical files. The other document sorts first: a hash-only search hits it.
    content = b"<html>same trip summary</html>"
    other = tmp_path / "aaaa-trip" / "aaaa-doc.1.html"
    target = tmp_path / "zzzz-trip" / "zzzz-doc.1.html"
    for path in (other, target):
        path.parent.mkdir()
        path.write_bytes(content)
    sha256 = hashlib.sha256(content).hexdigest()

    name = damage_file(tmp_path, "zzzz-doc", sha256)

    assert name == target.name
    assert target.read_bytes() != content
    assert other.read_bytes() == content
