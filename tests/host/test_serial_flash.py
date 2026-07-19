"""Host-side tests for the serial firmware-update safety policy."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

MODULE_PATH = Path(__file__).parents[2] / "tools" / "serial_flash.py"
SPEC = importlib.util.spec_from_file_location("serial_flash", MODULE_PATH)
assert SPEC and SPEC.loader
serial_flash = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = serial_flash
SPEC.loader.exec_module(serial_flash)


class ImageFactoryMixin:
    def setUp(self) -> None:
        super().setUp()
        self.signing_key = ec.generate_private_key(ec.SECP256R1())
        public_data = self.signing_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        temporary = tempfile.NamedTemporaryFile(delete=False)
        temporary.write(public_data)
        temporary.close()
        self.public_key_path = Path(temporary.name)
        self.addCleanup(self.public_key_path.unlink, missing_ok=True)

    def make_image(
        self,
        *,
        magic: int = serial_flash.MCUBOOT_MAGIC,
        load: int = serial_flash.ART_PI2_LOAD_ADDRESS,
        flags: int = serial_flash.IMAGE_F_RAM_LOAD,
        version: tuple[int, int, int, int] = (2, 0, 0, 7),
        sha_count: int = 1,
        key_hash_count: int = 1,
        signature_count: int = 1,
        corrupt_sha: bool = False,
        corrupt_key_hash: bool = False,
        corrupt_signature: bool = False,
        trailing: bytes = b"",
        protected: bool = False,
        regular_magic: int = serial_flash.IMAGE_TLV_INFO_MAGIC,
    ) -> tuple[Path, bytes]:
        body = bytes(range(64))
        protected_entries = b""
        if protected:
            protected_entries = struct.pack("<BxH", 0x50, 4) + b"\x01\x00\x00\x00"
        protected_blob = (
            struct.pack(
                "<HH",
                serial_flash.IMAGE_TLV_PROT_INFO_MAGIC,
                4 + len(protected_entries),
            )
            + protected_entries
            if protected
            else b""
        )

        header = struct.pack(
            "<IIHHIIBBHI4x",
            magic,
            load,
            32,
            len(protected_blob),
            len(body),
            flags,
            *version,
        )
        digest = hashlib.sha256(header + body + protected_blob).digest()
        stored_digest = bytes([digest[0] ^ 0xFF]) + digest[1:] if corrupt_sha else digest
        public_der = self.signing_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        key_hash = hashlib.sha256(public_der).digest()
        if corrupt_key_hash:
            key_hash = bytes([key_hash[0] ^ 0xFF]) + key_hash[1:]
        signature = self.signing_key.sign(
            header + body + protected_blob,
            ec.ECDSA(hashes.SHA256()),
        )
        if corrupt_signature:
            signature = signature[:-1] + bytes([signature[-1] ^ 0xFF])

        entries = b"".join(
            struct.pack("<BxH", serial_flash.IMAGE_TLV_SHA256, len(stored_digest))
            + stored_digest
            for _ in range(sha_count)
        )
        entries += b"".join(
            struct.pack("<BxH", serial_flash.IMAGE_TLV_KEYHASH, len(key_hash))
            + key_hash
            for _ in range(key_hash_count)
        )
        entries += b"".join(
            struct.pack("<BxH", serial_flash.IMAGE_TLV_ECDSA_SIG, len(signature))
            + signature
            for _ in range(signature_count)
        )
        regular_blob = struct.pack("<HH", regular_magic, 4 + len(entries)) + entries
        raw = header + body + protected_blob + regular_blob + trailing

        temporary = tempfile.NamedTemporaryFile(delete=False)
        temporary.write(raw)
        temporary.close()
        path = Path(temporary.name)
        self.addCleanup(path.unlink, missing_ok=True)
        return path, digest


class ImageValidationTests(ImageFactoryMixin, unittest.TestCase):
    def test_accepts_exact_ram_load_image_and_extracts_tlv_hash(self) -> None:
        path, digest = self.make_image(protected=True)
        image = serial_flash.validate_image(path, self.public_key_path)
        self.assertEqual(image.header.load_address, serial_flash.ART_PI2_LOAD_ADDRESS)
        self.assertEqual(image.header.version, serial_flash.ImageVersion(2, 0, 0, 7))
        self.assertEqual(image.image_hash, digest)
        self.assertEqual(image.data, path.read_bytes())

    def test_rejects_wrong_magic(self) -> None:
        path, _ = self.make_image(magic=0)
        with self.assertRaisesRegex(serial_flash.FlashError, "not an MCUboot image"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_wrong_load_address(self) -> None:
        path, _ = self.make_image(load=0x24000000)
        with self.assertRaisesRegex(serial_flash.FlashError, "expected PSRAM"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_non_ram_load_and_non_bootable_images(self) -> None:
        path, _ = self.make_image(flags=0)
        with self.assertRaisesRegex(serial_flash.FlashError, "RAM_LOAD"):
            serial_flash.validate_image(path, self.public_key_path)

        path, _ = self.make_image(
            flags=serial_flash.IMAGE_F_RAM_LOAD | serial_flash.IMAGE_F_NON_BOOTABLE
        )
        with self.assertRaisesRegex(serial_flash.FlashError, "non-bootable"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_padded_or_confirmed_slot_image_even_if_renamed(self) -> None:
        path, _ = self.make_image(trailing=b"\xff" * 256)
        with self.assertRaisesRegex(serial_flash.FlashError, "data after its final TLV"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_missing_or_duplicate_sha_tlv(self) -> None:
        path, _ = self.make_image(sha_count=0)
        with self.assertRaisesRegex(serial_flash.FlashError, "exactly one"):
            serial_flash.validate_image(path, self.public_key_path)

        path, _ = self.make_image(sha_count=2)
        with self.assertRaisesRegex(serial_flash.FlashError, "exactly one"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_corrupt_sha_and_tlv_magic(self) -> None:
        path, _ = self.make_image(corrupt_sha=True)
        with self.assertRaisesRegex(serial_flash.FlashError, "does not match"):
            serial_flash.validate_image(path, self.public_key_path)

        path, _ = self.make_image(regular_magic=0x1234)
        with self.assertRaisesRegex(serial_flash.FlashError, "TLV magic"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_unsigned_duplicate_or_corrupt_signature(self) -> None:
        path, _ = self.make_image(signature_count=0)
        with self.assertRaisesRegex(serial_flash.FlashError, "signature TLV"):
            serial_flash.validate_image(path, self.public_key_path)

        path, _ = self.make_image(signature_count=2)
        with self.assertRaisesRegex(serial_flash.FlashError, "signature TLV"):
            serial_flash.validate_image(path, self.public_key_path)

        path, _ = self.make_image(corrupt_signature=True)
        with self.assertRaisesRegex(serial_flash.FlashError, "signature is invalid"):
            serial_flash.validate_image(path, self.public_key_path)

    def test_rejects_wrong_key_hash_and_untrusted_signing_key(self) -> None:
        path, _ = self.make_image(corrupt_key_hash=True)
        with self.assertRaisesRegex(serial_flash.FlashError, "trusted public key"):
            serial_flash.validate_image(path, self.public_key_path)

        other_key = ec.generate_private_key(ec.SECP256R1()).public_key()
        other_public = tempfile.NamedTemporaryFile(delete=False)
        other_public.write(
            other_key.public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        other_public.close()
        other_public_path = Path(other_public.name)
        self.addCleanup(other_public_path.unlink, missing_ok=True)
        path, _ = self.make_image()
        with self.assertRaisesRegex(serial_flash.FlashError, "trusted public key"):
            serial_flash.validate_image(path, other_public_path)

    def test_rejects_non_p256_trusted_key(self) -> None:
        other_public = tempfile.NamedTemporaryFile(delete=False)
        other_public.write(
            ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        other_public.close()
        other_public_path = Path(other_public.name)
        self.addCleanup(other_public_path.unlink, missing_ok=True)
        path, _ = self.make_image()
        with self.assertRaisesRegex(serial_flash.FlashError, "not ECDSA P-256"):
            serial_flash.validate_image(path, other_public_path)


class StatePolicyTests(ImageFactoryMixin, unittest.TestCase):
    @staticmethod
    def state(
        slot: int,
        *,
        version: str = "1.0.0.0",
        digest: bytes | None = None,
        active: bool = False,
        confirmed: bool = False,
        pending: bool = False,
        permanent: bool = False,
    ) -> serial_flash.SlotState:
        return serial_flash.SlotState(
            image=0,
            slot=slot,
            version=version,
            image_hash=digest if digest is not None else bytes([slot + 1]) * 32,
            bootable=True,
            active=active,
            confirmed=confirmed,
            pending=pending,
            permanent=permanent,
        )

    def firmware(self) -> serial_flash.FirmwareImage:
        path, _ = self.make_image(version=(2, 0, 0, 7))
        return serial_flash.validate_image(path, self.public_key_path)

    def test_selects_opposite_physical_slot_only_for_verification(self) -> None:
        firmware = self.firmware()
        for active_slot in (0, 1):
            states = [self.state(active_slot, active=True, confirmed=True)]
            self.assertEqual(
                serial_flash.ensure_safe_for_upload(states, firmware), 1 - active_slot
            )

    def test_rejects_unconfirmed_active_image(self) -> None:
        with self.assertRaisesRegex(serial_flash.FlashError, "not confirmed"):
            serial_flash.ensure_safe_for_upload(
                [self.state(0, active=True, confirmed=False)], self.firmware()
            )

    def test_rejects_existing_pending_or_permanent_update(self) -> None:
        for flag in ("pending", "permanent"):
            other = self.state(1, **{flag: True})
            with self.subTest(flag=flag), self.assertRaisesRegex(
                serial_flash.FlashError, "in-progress update"
            ):
                serial_flash.ensure_safe_for_upload(
                    [self.state(0, active=True, confirmed=True), other], self.firmware()
                )

    def test_allows_old_confirmed_inactive_rollback_copy(self) -> None:
        target = serial_flash.ensure_safe_for_upload(
            [
                self.state(0, active=True, confirmed=True),
                self.state(1, version="0.9.0.0", confirmed=True),
            ],
            self.firmware(),
        )
        self.assertEqual(target, 1)

    def test_rejects_same_or_lower_version(self) -> None:
        for running in ("2.0.0.0", "3.0.0.0"):
            with self.subTest(running=running), self.assertRaisesRegex(
                serial_flash.FlashError, "not newer"
            ):
                serial_flash.ensure_safe_for_upload(
                    [self.state(0, version=running, active=True, confirmed=True)],
                    self.firmware(),
                )

    def test_rejects_multiple_active_and_invalid_hash(self) -> None:
        with self.assertRaisesRegex(serial_flash.FlashError, "2 active"):
            serial_flash.active_image(
                [self.state(0, active=True), self.state(1, active=True)]
            )
        with self.assertRaisesRegex(serial_flash.FlashError, "invalid hash"):
            serial_flash.active_image(
                [self.state(0, active=True, digest=b"short")]
            )

    def test_converts_typed_client_response(self) -> None:
        response = SimpleNamespace(
            images=[
                SimpleNamespace(
                    image=None,
                    slot=0,
                    version="1.2.3.4",
                    hash=b"a" * 32,
                    bootable=True,
                    active=True,
                    confirmed=True,
                    pending=None,
                    permanent=None,
                )
            ]
        )
        state = serial_flash.states_from_response(response)[0]
        self.assertEqual(state.image, 0)
        self.assertTrue(state.active)
        self.assertFalse(state.pending)


class ParserTests(unittest.TestCase):
    def test_safe_timeout_defaults(self) -> None:
        args = serial_flash.make_parser().parse_args(["--device", "/dev/fake"])
        self.assertEqual(args.request_timeout, 90.0)
        self.assertEqual(args.first_upload_timeout, 90.0)
        self.assertEqual(args.connect_timeout, 5.0)
        self.assertEqual(args.boot_timeout, 30.0)
        self.assertEqual(Path(args.public_key), serial_flash.DEFAULT_PUBLIC_KEY)

    def test_list_defaults_to_false(self) -> None:
        args = serial_flash.make_parser().parse_args(["--device", "/dev/fake"])
        self.assertFalse(args.list)
        self.assertIsNone(args.image)


class FakeBackend:
    def __init__(
        self,
        firmware: serial_flash.FirmwareImage,
        *,
        active_slot: int = 0,
        active_confirmed: bool = True,
        active_hash: bytes | None = None,
        mismatch_upload_hash: bool = False,
    ) -> None:
        self.firmware = firmware
        self.events: list[object] = []
        self.mismatch_upload_hash = mismatch_upload_hash
        self.states = [
            serial_flash.SlotState(
                image=0,
                slot=active_slot,
                version="1.0.0.0",
                image_hash=active_hash or b"A" * 32,
                bootable=True,
                active=True,
                confirmed=active_confirmed,
            )
        ]

    def factory(self) -> FakeSession:
        return FakeSession(self)

    def replace_slot(self, new_state: serial_flash.SlotState) -> None:
        self.states = [state for state in self.states if state.slot != new_state.slot]
        self.states.append(new_state)
        self.states.sort(key=lambda state: state.slot)


class FakeSession:
    def __init__(self, backend: FakeBackend) -> None:
        self.backend = backend

    async def __aenter__(self) -> FakeSession:
        self.backend.events.append("connect")
        return self

    async def __aexit__(self, *args: object) -> None:
        self.backend.events.append("disconnect")

    async def list_images(self) -> list[serial_flash.SlotState]:
        self.backend.events.append("list")
        return list(self.backend.states)

    async def list_images_raw(self) -> tuple[list[serial_flash.SlotState], str]:
        self.backend.events.append("list")
        return list(self.backend.states), "NotApplicable"

    async def upload(
        self,
        data: bytes,
        *,
        image: int,
        upgrade: bool,
        first_timeout_s: float,
        subsequent_timeout_s: float,
    ):
        self.backend.events.append(("upload", image, upgrade, len(data)))
        active = serial_flash.active_image(self.backend.states)
        target = 1 - active.slot
        digest = (
            b"M" * 32
            if self.backend.mismatch_upload_hash
            else self.backend.firmware.image_hash
        )
        self.backend.replace_slot(
            serial_flash.SlotState(
                image=0,
                slot=target,
                version=str(self.backend.firmware.header.version),
                image_hash=digest,
                bootable=True,
            )
        )
        yield len(data)

    async def set_state(
        self, image_hash: bytes, *, confirm: bool
    ) -> list[serial_flash.SlotState]:
        self.backend.events.append(("set_state", image_hash, confirm))
        if confirm:
            active = serial_flash.active_image(self.backend.states)
            if active.image_hash == image_hash:
                self.backend.replace_slot(replace(active, confirmed=True))
        else:
            for state in list(self.backend.states):
                if state.image_hash == image_hash:
                    self.backend.replace_slot(
                        replace(state, pending=True, permanent=False)
                    )
                    break
        return list(self.backend.states)

    async def reset(self) -> None:
        self.backend.events.append("reset")
        pending = next(state for state in self.backend.states if state.pending)
        for state in list(self.backend.states):
            self.backend.replace_slot(
                replace(
                    state,
                    active=state.slot == pending.slot,
                    pending=False,
                    confirmed=False if state.slot == pending.slot else state.confirmed,
                )
            )


class WorkflowTests(ImageFactoryMixin, unittest.IsolatedAsyncioTestCase):
    def args(self, image: Path, **overrides: object) -> argparse.Namespace:
        values: dict[str, object] = {
            "device": "/dev/fake",
            "image": str(image),
            "public_key": str(self.public_key_path),
            "baudrate": 115200,
            "request_timeout": 5.0,
            "first_upload_timeout": 40.0,
            "connect_timeout": 5.0,
            "boot_timeout": 1.0,
            "no_reset": False,
            "confirm_after_boot": False,
            "confirm_running": False,
            "list": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def image_and_backend(self, **backend_args: object):
        path, _ = self.make_image(version=(2, 0, 0, 7))
        firmware = serial_flash.validate_image(path, self.public_key_path)
        return path, firmware, FakeBackend(firmware, **backend_args)

    async def test_upload_always_sends_standard_image_zero_from_both_active_slots(self) -> None:
        for active_slot in (0, 1):
            with self.subTest(active_slot=active_slot):
                path, _, backend = self.image_and_backend(active_slot=active_slot)
                await serial_flash.run(
                    self.args(path, no_reset=True), backend.factory
                )
                uploads = [event for event in backend.events if isinstance(event, tuple) and event[0] == "upload"]
                self.assertEqual(uploads, [("upload", 0, True, path.stat().st_size)])
                self.assertNotIn("reset", backend.events)

    async def test_default_flow_tests_and_resets_but_does_not_confirm(self) -> None:
        path, firmware, backend = self.image_and_backend()
        await serial_flash.run(self.args(path), backend.factory)
        self.assertIn(("set_state", firmware.image_hash, False), backend.events)
        self.assertIn("reset", backend.events)
        self.assertNotIn(("set_state", firmware.image_hash, True), backend.events)

    async def test_hash_mismatch_stops_before_test_or_reset(self) -> None:
        path, firmware, backend = self.image_and_backend(mismatch_upload_hash=True)
        with self.assertRaisesRegex(serial_flash.FlashError, "does not match"):
            await serial_flash.run(self.args(path), backend.factory)
        self.assertNotIn(("set_state", firmware.image_hash, False), backend.events)
        self.assertNotIn("reset", backend.events)

    async def test_invalid_signature_stops_before_connecting(self) -> None:
        path, _ = self.make_image(corrupt_signature=True)
        factory = mock.Mock()
        with self.assertRaisesRegex(serial_flash.FlashError, "signature is invalid"):
            await serial_flash.run(self.args(path), factory)
        factory.assert_not_called()

    async def test_unconfirmed_initial_state_stops_before_upload(self) -> None:
        path, _, backend = self.image_and_backend(active_confirmed=False)
        with self.assertRaisesRegex(serial_flash.FlashError, "not confirmed"):
            await serial_flash.run(self.args(path), backend.factory)
        self.assertFalse(any(isinstance(event, tuple) and event[0] == "upload" for event in backend.events))

    async def test_confirm_running_never_uploads_or_resets(self) -> None:
        path, firmware, backend = self.image_and_backend(
            active_confirmed=False,
        )
        backend.states = [
            replace(
                backend.states[0],
                image_hash=firmware.image_hash,
                version=str(firmware.header.version),
            )
        ]
        await serial_flash.run(
            self.args(path, confirm_running=True), backend.factory
        )
        self.assertIn(("set_state", firmware.image_hash, True), backend.events)
        self.assertFalse(any(isinstance(event, tuple) and event[0] == "upload" for event in backend.events))
        self.assertNotIn("reset", backend.events)

    async def test_confirm_running_rejects_wrong_local_hash(self) -> None:
        path, firmware, backend = self.image_and_backend(active_confirmed=False)
        with self.assertRaisesRegex(serial_flash.FlashError, "refusing to confirm"):
            await serial_flash.run(
                self.args(path, confirm_running=True), backend.factory
            )
        self.assertNotIn(("set_state", firmware.image_hash, True), backend.events)

    async def test_confirm_after_boot_rechecks_hash_then_confirms(self) -> None:
        path, firmware, backend = self.image_and_backend()
        with mock.patch.object(serial_flash, "RESET_SETTLE_SECONDS", 0):
            await serial_flash.run(
                self.args(path, confirm_after_boot=True), backend.factory
            )
        self.assertIn("reset", backend.events)
        self.assertIn(("set_state", firmware.image_hash, True), backend.events)
        active = serial_flash.active_image(backend.states)
        self.assertEqual(active.image_hash, firmware.image_hash)
        self.assertTrue(active.confirmed)

    async def test_list_never_mutates_device(self) -> None:
        path, _, backend = self.image_and_backend()
        args = self.args(path, list=True)
        args.image = None
        await serial_flash.run(args, backend.factory)
        self.assertEqual(backend.events, ["connect", "list", "disconnect"])
        self.assertFalse(
            any(isinstance(event, tuple) and event[0] == "upload" for event in backend.events)
        )
        self.assertNotIn("reset", backend.events)

    async def test_list_highlights_slot_matching_local_image(self) -> None:
        path, firmware, backend = self.image_and_backend()
        backend.replace_slot(
            serial_flash.SlotState(
                image=0,
                slot=1,
                version="0.1.0.0",
                image_hash=firmware.image_hash,
                bootable=True,
                confirmed=True,
            )
        )
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            await serial_flash.run(self.args(path, list=True), backend.factory)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["splitStatus"], "NotApplicable")
        self.assertEqual(payload["localImageHash"], firmware.image_hash.hex())
        by_slot = {entry["slot"]: entry for entry in payload["images"]}
        self.assertEqual(by_slot[1]["hash"], firmware.image_hash.hex())
        self.assertTrue(by_slot[1].get("matchesLocalImage"))
        self.assertNotIn("matchesLocalImage", by_slot[0])


if __name__ == "__main__":
    unittest.main()
