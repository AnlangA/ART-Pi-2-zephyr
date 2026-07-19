# SPDX-License-Identifier: Apache-2.0
"""Tests for firmware signing key provisioning checks."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

MODULE_PATH = Path(__file__).parents[2] / "tools" / "firmware_signing.py"
SPEC = importlib.util.spec_from_file_location("firmware_signing", MODULE_PATH)
assert SPEC and SPEC.loader
firmware_signing = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(firmware_signing)


class FirmwareSigningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.private_path = self.root / "private.pem"
        self.public_path = self.root / "public.pem"

    def test_generates_matching_p256_pair_with_private_permissions(self) -> None:
        firmware_signing.generate_key_pair(self.private_path, self.public_path)
        firmware_signing.validate_key_pair(self.private_path, self.public_path)

        if os.name == "posix":
            self.assertEqual(self.private_path.stat().st_mode & 0o777, 0o600)
        self.assertIsInstance(
            firmware_signing.load_private_key(self.private_path).curve,
            ec.SECP256R1,
        )

    def test_refuses_to_overwrite_existing_key(self) -> None:
        self.private_path.write_bytes(b"already exists")
        with self.assertRaisesRegex(firmware_signing.SigningKeyError, "overwrite"):
            firmware_signing.generate_key_pair(self.private_path, self.public_path)

    def test_rejects_mismatched_pair(self) -> None:
        firmware_signing.generate_key_pair(self.private_path, self.public_path)
        other_key = ec.generate_private_key(ec.SECP256R1())
        self.public_path.write_bytes(
            other_key.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        with self.assertRaisesRegex(firmware_signing.SigningKeyError, "does not match"):
            firmware_signing.validate_key_pair(self.private_path, self.public_path)

    @unittest.skipUnless(os.name == "posix", "POSIX permission check")
    def test_rejects_group_or_world_readable_private_key(self) -> None:
        firmware_signing.generate_key_pair(self.private_path, self.public_path)
        self.private_path.chmod(0o644)
        with self.assertRaisesRegex(firmware_signing.SigningKeyError, "unsafe permissions"):
            firmware_signing.validate_key_pair(self.private_path, self.public_path)


if __name__ == "__main__":
    unittest.main()
