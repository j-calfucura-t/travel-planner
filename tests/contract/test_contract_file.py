"""The supplied provider contract must never change."""

import hashlib

from tests.support.openapi import CONTRACT_PATH

EXPECTED_SHA256 = "9bf9b93e1083a76a373019562e5f3880466fe349b2afc5d1ea1c12f74c291be9"


def test_contract_file_hash_unchanged() -> None:
    assert hashlib.sha256(CONTRACT_PATH.read_bytes()).hexdigest() == EXPECTED_SHA256
