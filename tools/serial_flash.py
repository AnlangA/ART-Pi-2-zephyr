#!/usr/bin/env python3
"""Safely update an ART-Pi2 MCUboot image through the UART4 console."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import struct
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

MCUBOOT_MAGIC = 0x96F3B83D
IMAGE_F_NON_BOOTABLE = 0x10
IMAGE_F_RAM_LOAD = 0x20
IMAGE_TLV_PROT_INFO_MAGIC = 0x6908
IMAGE_TLV_INFO_MAGIC = 0x6907
IMAGE_TLV_KEYHASH = 0x01
IMAGE_TLV_SHA256 = 0x10
IMAGE_TLV_ECDSA_SIG = 0x22
ART_PI2_LOAD_ADDRESS = 0x90000000
ART_PI2_SLOT_SIZE = 30 * 1024 * 1024
MCUBOOT_UPDATE_FOOTER_SIZE = 0x30
DEFAULT_IMAGE = Path("build/app/zephyr/zephyr.signed.bin")
DEFAULT_PUBLIC_KEY = (
    Path(__file__).resolve().parents[1] / "keys" / "firmware-signing-public.pem"
)
RESET_SETTLE_SECONDS = 1.0
RECONNECT_POLL_SECONDS = 0.5

_IMAGE_HEADER = struct.Struct("<IIHHIIBBHI4x")
_TLV_INFO = struct.Struct("<HH")
_TLV = struct.Struct("<BxH")


class FlashError(RuntimeError):
    """A preflight, protocol, or image-state check failed."""


@dataclass(frozen=True, order=True)
class ImageVersion:
    major: int
    minor: int
    revision: int
    build: int

    @property
    def boot_order(self) -> tuple[int, int, int]:
        """Fields compared by this firmware's MCUboot/image-manager policy."""
        return self.major, self.minor, self.revision

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.revision}+{self.build}"


@dataclass(frozen=True)
class ImageHeader:
    load_address: int
    header_size: int
    protected_tlv_size: int
    image_size: int
    flags: int
    version: ImageVersion


@dataclass(frozen=True)
class FirmwareImage:
    path: Path
    data: bytes
    header: ImageHeader
    image_hash: bytes


@dataclass(frozen=True)
class SlotState:
    image: int
    slot: int
    version: str
    image_hash: bytes | None = None
    bootable: bool = False
    pending: bool = False
    confirmed: bool = False
    active: bool = False
    permanent: bool = False


class DeviceSession(Protocol):
    async def __aenter__(self) -> DeviceSession: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: Any,
    ) -> None: ...

    async def list_images(self) -> list[SlotState]: ...

    async def list_images_raw(self) -> tuple[list[SlotState], str]: ...

    def upload(
        self,
        data: bytes,
        *,
        image: int,
        upgrade: bool,
        first_timeout_s: float,
        subsequent_timeout_s: float,
    ) -> AsyncIterator[int]: ...

    async def set_state(self, image_hash: bytes, *, confirm: bool) -> list[SlotState]: ...

    async def reset(self) -> None: ...


SessionFactory = Callable[[], DeviceSession]


def _parse_tlv_region(
    raw: bytes, offset: int, expected_magic: int, description: str
) -> tuple[int, list[tuple[int, bytes]]]:
    if offset < 0 or offset + _TLV_INFO.size > len(raw):
        raise FlashError(f"{description} TLV header exceeds the firmware file")

    magic, total = _TLV_INFO.unpack_from(raw, offset)
    if magic != expected_magic:
        raise FlashError(
            f"invalid {description} TLV magic 0x{magic:04x}; expected 0x{expected_magic:04x}"
        )
    if total < _TLV_INFO.size or offset + total > len(raw):
        raise FlashError(f"invalid {description} TLV total length {total}")

    entries: list[tuple[int, bytes]] = []
    cursor = offset + _TLV_INFO.size
    end = offset + total
    while cursor < end:
        if cursor + _TLV.size > end:
            raise FlashError(f"truncated {description} TLV entry header")
        tlv_type, length = _TLV.unpack_from(raw, cursor)
        cursor += _TLV.size
        if cursor + length > end:
            raise FlashError(f"truncated {description} TLV entry 0x{tlv_type:02x}")
        entries.append((tlv_type, raw[cursor : cursor + length]))
        cursor += length

    return end, entries


def _load_public_key(path: Path) -> tuple[Any, bytes]:
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError as exc:
        requirements = Path(__file__).with_name("requirements-serial-dfu.txt").resolve()
        raise FlashError(
            "firmware signature verification support is not installed; run "
            f"`python -m pip install -r {requirements}`"
        ) from exc

    try:
        encoded = path.read_bytes()
    except OSError as exc:
        raise FlashError(f"cannot read trusted firmware public key {path}: {exc}") from exc
    try:
        key = serialization.load_pem_public_key(encoded)
    except (TypeError, ValueError) as exc:
        raise FlashError(f"trusted firmware key {path} is not a valid PEM public key") from exc
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise FlashError(f"trusted firmware key {path} is not ECDSA P-256")
    public_der = key.public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return key, public_der


def validate_image(path: Path, public_key_path: Path) -> FirmwareImage:
    """Parse and authenticate an exact, unpadded MCUboot RAM-load image."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise FlashError(f"cannot read firmware image {path}: {exc}") from exc

    if len(raw) < _IMAGE_HEADER.size:
        raise FlashError(f"{path} is too short to contain an MCUboot header")

    (
        magic,
        load_address,
        header_size,
        protected_tlv_size,
        image_size,
        flags,
        version_major,
        version_minor,
        version_revision,
        version_build,
    ) = _IMAGE_HEADER.unpack_from(raw)

    if magic != MCUBOOT_MAGIC:
        raise FlashError(
            f"{path} is not an MCUboot image (magic 0x{magic:08x}, "
            f"expected 0x{MCUBOOT_MAGIC:08x})"
        )
    if load_address != ART_PI2_LOAD_ADDRESS:
        raise FlashError(
            f"image load address is 0x{load_address:08x}, expected PSRAM at "
            f"0x{ART_PI2_LOAD_ADDRESS:08x}"
        )
    if not flags & IMAGE_F_RAM_LOAD:
        raise FlashError("image is missing the MCUboot RAM_LOAD flag")
    if flags & IMAGE_F_NON_BOOTABLE:
        raise FlashError("image is marked non-bootable")
    if header_size < _IMAGE_HEADER.size:
        raise FlashError(f"invalid MCUboot header size {header_size}")

    body_end = header_size + image_size
    if body_end > len(raw):
        raise FlashError("MCUboot header/image lengths exceed the firmware file")

    regular_tlv_offset = body_end
    if protected_tlv_size:
        protected_end, _ = _parse_tlv_region(
            raw, body_end, IMAGE_TLV_PROT_INFO_MAGIC, "protected"
        )
        if protected_end - body_end != protected_tlv_size:
            raise FlashError(
                "protected TLV length does not match the MCUboot header "
                f"({protected_end - body_end} != {protected_tlv_size})"
            )
        regular_tlv_offset = protected_end

    logical_end, regular_tlvs = _parse_tlv_region(
        raw, regular_tlv_offset, IMAGE_TLV_INFO_MAGIC, "regular"
    )
    if logical_end != len(raw):
        raise FlashError(
            "firmware contains data after its final TLV; padded/test/confirmed slot "
            "images are not valid serial updates"
        )
    if len(raw) > ART_PI2_SLOT_SIZE - MCUBOOT_UPDATE_FOOTER_SIZE:
        raise FlashError("firmware leaves no room for the MCUboot slot trailer")

    sha_tlvs = [value for tlv_type, value in regular_tlvs if tlv_type == IMAGE_TLV_SHA256]
    if len(sha_tlvs) != 1:
        raise FlashError(f"expected exactly one MCUboot SHA-256 TLV, found {len(sha_tlvs)}")
    if len(sha_tlvs[0]) != hashlib.sha256().digest_size:
        raise FlashError(f"invalid MCUboot SHA-256 TLV length {len(sha_tlvs[0])}")

    calculated_hash = hashlib.sha256(raw[:regular_tlv_offset]).digest()
    if sha_tlvs[0] != calculated_hash:
        raise FlashError("MCUboot SHA-256 TLV does not match the image contents")

    public_key, public_der = _load_public_key(public_key_path)
    key_hash_tlvs = [
        value for tlv_type, value in regular_tlvs if tlv_type == IMAGE_TLV_KEYHASH
    ]
    if len(key_hash_tlvs) != 1:
        raise FlashError(
            f"expected exactly one MCUboot key-hash TLV, found {len(key_hash_tlvs)}"
        )
    trusted_key_hash = hashlib.sha256(public_der).digest()
    if key_hash_tlvs[0] != trusted_key_hash:
        raise FlashError("firmware was not signed by the trusted public key")

    signature_tlvs = [
        value for tlv_type, value in regular_tlvs if tlv_type == IMAGE_TLV_ECDSA_SIG
    ]
    if len(signature_tlvs) != 1:
        raise FlashError(
            "expected exactly one MCUboot ECDSA P-256 signature TLV, "
            f"found {len(signature_tlvs)}"
        )
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec

        public_key.verify(
            signature_tlvs[0],
            raw[:regular_tlv_offset],
            ec.ECDSA(hashes.SHA256()),
        )
    except InvalidSignature as exc:
        raise FlashError("firmware ECDSA P-256 signature is invalid") from exc
    except ValueError as exc:
        raise FlashError("firmware ECDSA P-256 signature is malformed") from exc

    header = ImageHeader(
        load_address=load_address,
        header_size=header_size,
        protected_tlv_size=protected_tlv_size,
        image_size=image_size,
        flags=flags,
        version=ImageVersion(
            version_major, version_minor, version_revision, version_build
        ),
    )
    return FirmwareImage(path=path, data=raw, header=header, image_hash=calculated_hash)


def _bool_field(value: Any) -> bool:
    return value is True


def states_from_response(response: Any) -> list[SlotState]:
    entries = getattr(response, "images", None)
    if not isinstance(entries, list):
        raise FlashError("MCUmgr image-state response has no image list")

    states: list[SlotState] = []
    for entry in entries:
        image = getattr(entry, "image", 0)
        image = 0 if image is None else image
        slot = getattr(entry, "slot", None)
        version = getattr(entry, "version", None)
        digest = getattr(entry, "hash", None)
        if not isinstance(image, int) or not isinstance(slot, int) or not isinstance(version, str):
            raise FlashError("MCUmgr returned an invalid image-state entry")
        if digest is not None:
            try:
                digest = bytes(digest)
            except (TypeError, ValueError) as exc:
                raise FlashError("MCUmgr returned an invalid image hash") from exc
        states.append(
            SlotState(
                image=image,
                slot=slot,
                version=version,
                image_hash=digest,
                bootable=_bool_field(getattr(entry, "bootable", False)),
                pending=_bool_field(getattr(entry, "pending", False)),
                confirmed=_bool_field(getattr(entry, "confirmed", False)),
                active=_bool_field(getattr(entry, "active", False)),
                permanent=_bool_field(getattr(entry, "permanent", False)),
            )
        )
    return validate_states(states)


def validate_states(states: Sequence[SlotState]) -> list[SlotState]:
    image_zero = [state for state in states if state.image == 0]
    if not image_zero:
        raise FlashError("device reported no state for image 0")

    seen_slots: set[int] = set()
    for state in image_zero:
        if state.slot not in (0, 1):
            raise FlashError(f"device returned invalid image 0 slot {state.slot}")
        if state.slot in seen_slots:
            raise FlashError(f"device returned duplicate state for image 0 slot {state.slot}")
        seen_slots.add(state.slot)
        if state.image_hash is not None and len(state.image_hash) != hashlib.sha256().digest_size:
            raise FlashError(f"device returned an invalid hash for image 0 slot {state.slot}")
    return image_zero


def active_image(states: Sequence[SlotState]) -> SlotState:
    active = [state for state in validate_states(states) if state.active]
    if len(active) != 1:
        raise FlashError(f"device reported {len(active)} active image 0 slots; expected exactly one")
    if active[0].image_hash is None:
        raise FlashError("active image has no SHA-256 hash")
    return active[0]


def image_in_slot(states: Sequence[SlotState], slot: int) -> SlotState:
    matches = [state for state in validate_states(states) if state.slot == slot]
    if len(matches) != 1:
        raise FlashError(f"device did not report image 0 slot {slot}")
    return matches[0]


def inactive_slot(states: Sequence[SlotState]) -> int:
    return 1 - active_image(states).slot


def _device_version(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[.+-].*)?", value)
    if match is None:
        raise FlashError(f"device returned an unsupported image version {value!r}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def ensure_safe_for_upload(states: Sequence[SlotState], firmware: FirmwareImage) -> int:
    checked = validate_states(states)
    active = active_image(checked)
    if not active.confirmed:
        raise FlashError(
            "the running image is not confirmed; confirming it or resetting to let "
            "MCUboot roll back is required before another upload"
        )

    unsafe = [
        state
        for state in checked
        if not state.active and (state.pending or state.permanent)
    ]
    if unsafe:
        state = unsafe[0]
        raise FlashError(
            f"image 0 slot {state.slot} is already pending/permanent; refusing to overwrite "
            "an in-progress update"
        )

    if firmware.image_hash == active.image_hash:
        raise FlashError("the selected firmware is already the confirmed active image")

    running_version = _device_version(active.version)
    if firmware.header.version.boot_order <= running_version:
        raise FlashError(
            f"firmware version {firmware.header.version} is not newer than running "
            f"version {active.version}; bump app/VERSION before upgrading"
        )

    return 1 - active.slot


class SmpSession:
    """Thin adapter around an unmodified smpclient installation."""

    def __init__(
        self,
        device: str,
        baudrate: int,
        request_timeout_s: float,
        connect_timeout_s: float,
    ) -> None:
        self._device = device
        self._baudrate = baudrate
        self._request_timeout_s = request_timeout_s
        self._connect_timeout_s = connect_timeout_s
        self._client: Any = None
        self._success: Any = None
        self._ImageStatesRead: Any = None
        self._ImageStatesWrite: Any = None
        self._ResetWrite: Any = None

    async def __aenter__(self) -> SmpSession:
        try:
            from smpclient import SMPClient
            from smpclient.generics import success
            from smpclient.requests.image_management import ImageStatesRead, ImageStatesWrite
            from smpclient.requests.os_management import ResetWrite
            from smpclient.transport.serial import Auto, SMPSerialTransport
        except ImportError as exc:
            requirements = Path(__file__).with_name("requirements-serial-dfu.txt").resolve()
            raise FlashError(
                "smpclient serial support is not installed; run "
                f"`python -m pip install -r {requirements}`"
            ) from exc

        transport = SMPSerialTransport(Auto(), baudrate=self._baudrate)
        self._client = SMPClient(transport, self._device, timeout_s=self._request_timeout_s)
        self._success = success
        self._ImageStatesRead = ImageStatesRead
        self._ImageStatesWrite = ImageStatesWrite
        self._ResetWrite = ResetWrite
        await self._client.connect(connect_timeout_s=self._connect_timeout_s)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: Any,
    ) -> None:
        if self._client is not None:
            await self._client.disconnect()

    async def _request(self, request: Any, operation: str) -> Any:
        response = await self._client.request(request, timeout_s=self._request_timeout_s)
        if not self._success(response):
            raise FlashError(f"MCUmgr {operation} failed: {response}")
        return response

    async def list_images(self) -> list[SlotState]:
        response = await self._request(self._ImageStatesRead(), "image state read")
        return states_from_response(response)

    async def list_images_raw(self) -> tuple[list[SlotState], str]:
        response = await self._request(self._ImageStatesRead(), "image state read")
        states = states_from_response(response)
        split_status = getattr(response, "splitStatus", None)
        if not isinstance(split_status, str) or not split_status:
            # Single-image firmware always reports NotApplicable; keep that as
            # the safe fallback rather than emitting a missing/empty field.
            split_status = "NotApplicable"
        return states, split_status

    async def set_state(self, image_hash: bytes, *, confirm: bool) -> list[SlotState]:
        response = await self._request(
            self._ImageStatesWrite(hash=image_hash, confirm=confirm),
            "image confirmation" if confirm else "test selection",
        )
        return states_from_response(response)

    async def reset(self) -> None:
        await self._request(self._ResetWrite(), "reset")

    async def upload(
        self,
        data: bytes,
        *,
        image: int,
        upgrade: bool,
        first_timeout_s: float,
        subsequent_timeout_s: float,
    ) -> AsyncIterator[int]:
        # smpclient calls this argument "slot", but it encodes the standard SMP
        # `image` field.  This single-image firmware must always send image=0;
        # Zephyr then chooses the inactive physical slot.
        async for offset in self._client.upload(
            data,
            slot=image,
            upgrade=upgrade,
            first_timeout_s=first_timeout_s,
            subsequent_timeout_s=subsequent_timeout_s,
            use_sha=True,
        ):
            yield offset


def make_session_factory(args: argparse.Namespace) -> SessionFactory:
    return lambda: SmpSession(
        args.device,
        args.baudrate,
        args.request_timeout,
        args.connect_timeout,
    )


async def confirm_running_image(
    factory: SessionFactory, expected_hash: bytes
) -> SlotState:
    async with factory() as client:
        before = active_image(await client.list_images())
        if before.image_hash != expected_hash:
            raise FlashError(
                "refusing to confirm: active image hash "
                f"{before.image_hash.hex() if before.image_hash else '<missing>'} does not "
                f"match local image {expected_hash.hex()}"
            )
        if before.confirmed:
            return before

        await client.set_state(expected_hash, confirm=True)
        after = active_image(await client.list_images())
        if after.image_hash != expected_hash or not after.confirmed:
            raise FlashError("device did not confirm the expected active image")
        return after


async def wait_for_active_hash(
    factory: SessionFactory, expected_hash: bytes, timeout_s: float
) -> SlotState:
    deadline = asyncio.get_running_loop().time() + timeout_s
    last_error: Exception | None = None
    while asyncio.get_running_loop().time() < deadline:
        try:
            async with factory() as client:
                active = active_image(await client.list_images())
                if active.image_hash == expected_hash:
                    return active
                last_error = FlashError(
                    f"device still reports active hash {active.image_hash.hex()}"
                )
        except Exception as exc:  # Serial disconnects are expected while MCUboot starts.
            last_error = exc
        await asyncio.sleep(RECONNECT_POLL_SECONDS)
    raise FlashError(
        f"uploaded image did not become active within {timeout_s:g}s: {last_error}"
    )


async def flash_firmware(
    args: argparse.Namespace,
    firmware: FirmwareImage,
    factory: SessionFactory,
) -> None:
    print(
        f"Preflight OK: {firmware.path} ({len(firmware.data)} bytes), "
        f"version={firmware.header.version}, hash={firmware.image_hash.hex()}, "
        "signature=ECDSA-P256"
    )

    async with factory() as client:
        initial = await client.list_images()
        target_slot = ensure_safe_for_upload(initial, firmware)
        print(f"Device online; updating inactive physical slot {target_slot}")

        print("Uploading with standard SMP image=0 and progressive erase...")
        last_reported = -10
        async for offset in client.upload(
            firmware.data,
            image=0,
            upgrade=True,
            first_timeout_s=args.first_upload_timeout,
            subsequent_timeout_s=args.request_timeout,
        ):
            percent = min(100, (100 * offset) // len(firmware.data))
            if percent >= last_reported + 10 or offset == len(firmware.data):
                print(f"  {percent:3d}% ({offset}/{len(firmware.data)} bytes)")
                last_reported = percent

        uploaded = image_in_slot(await client.list_images(), target_slot)
        if uploaded.image_hash != firmware.image_hash:
            actual = uploaded.image_hash.hex() if uploaded.image_hash else "<missing>"
            raise FlashError(
                f"uploaded slot hash {actual} does not match local MCUboot TLV "
                f"{firmware.image_hash.hex()}"
            )
        if not uploaded.bootable:
            raise FlashError(f"uploaded image in slot {target_slot} is not bootable")

        selected = image_in_slot(
            await client.set_state(firmware.image_hash, confirm=False), target_slot
        )
        if not selected.pending or selected.permanent:
            raise FlashError("device did not mark the uploaded image for a rollback-safe test boot")
        print(f"Slot {target_slot} verified and marked for a rollback-safe test boot")

        if args.no_reset:
            print("Reset skipped; the verified image remains pending")
            return

        print("Resetting into the uploaded image...")
        await client.reset()

    if not args.confirm_after_boot:
        print(
            "Test boot requested. After application health checks, run this tool with "
            "--confirm-running and the same --image file."
        )
        return

    print(
        "WARNING: --confirm-after-boot checks only that SMP responds from the new hash; "
        "it is not an application health check."
    )
    await asyncio.sleep(RESET_SETTLE_SECONDS)
    await wait_for_active_hash(factory, firmware.image_hash, args.boot_timeout)
    await confirm_running_image(factory, firmware.image_hash)
    print("Serial firmware update completed and the expected running image was confirmed")


async def list_device_images(factory: SessionFactory, firmware: FirmwareImage | None) -> None:
    """Print the current MCUboot image-state as JSON without changing device state.

    The shape mirrors the upstream ``mcumgr-client list`` output (SMP image
    management response) so it can be diffed or parsed by external tooling.
    When ``firmware`` is provided its hash is reported as the top-level
    ``localImageHash`` field for at-a-glance comparison against any slot;
    it is never injected into the device-side per-slot payload.
    """
    local_hash = firmware.image_hash.hex() if firmware is not None else None
    async with factory() as client:
        states, split_status = await client.list_images_raw()

    images = []
    for state in states:
        digest = state.image_hash.hex() if state.image_hash is not None else None
        entry = {
            "image": state.image,
            "slot": state.slot,
            "version": state.version,
            "hash": digest,
            "bootable": state.bootable,
            "pending": state.pending,
            "confirmed": state.confirmed,
            "active": state.active,
            "permanent": state.permanent,
        }
        if (
            local_hash is not None
            and digest is not None
            and digest == local_hash
        ):
            entry["matchesLocalImage"] = True
        images.append(entry)

    payload: dict[str, Any] = {
        "images": images,
        "splitStatus": split_status,
    }
    if local_hash is not None:
        payload["localImageHash"] = local_hash

    print(json.dumps(payload, indent=2))


async def run(args: argparse.Namespace, factory: SessionFactory | None = None) -> None:
    session_factory = factory or make_session_factory(args)

    if args.list:
        firmware: FirmwareImage | None = None
        if args.image is not None:
            firmware = validate_image(Path(args.image), Path(args.public_key))
        await list_device_images(session_factory, firmware)
        return

    image_path = Path(args.image) if args.image is not None else DEFAULT_IMAGE
    firmware = validate_image(image_path, Path(args.public_key))

    if args.confirm_running:
        confirmed = await confirm_running_image(session_factory, firmware.image_hash)
        print(
            f"Confirmed active image 0 slot {confirmed.slot}: "
            f"version={confirmed.version} hash={firmware.image_hash.hex()}"
        )
        return

    await flash_firmware(args, firmware, session_factory)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Safely update ART-Pi2 over the shared UART4 Zephyr console using "
            "unmodified smpclient"
        )
    )
    parser.add_argument("--device", required=True, help="ST-Link VCP device, e.g. /dev/ttyACM0")
    parser.add_argument(
        "--image",
        help=f"unpadded zephyr.signed.bin (default for updates: {DEFAULT_IMAGE})",
    )
    parser.add_argument(
        "--public-key",
        default=str(DEFAULT_PUBLIC_KEY),
        help="trusted ECDSA P-256 firmware signing public key",
    )
    parser.add_argument("--baudrate", type=int, default=115200)
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=90.0,
        help=(
            "per-request timeout in seconds, including progressive sector erase "
            "and the final whole-image SHA-256 check; external NOR sectors can take "
            "tens of seconds each, so the default leaves headroom for large images"
        ),
    )
    parser.add_argument(
        "--first-upload-timeout",
        type=float,
        default=90.0,
        help="first upload request timeout in seconds; the device may pre-erase the slot",
    )
    parser.add_argument("--connect-timeout", type=float, default=5.0)
    parser.add_argument("--boot-timeout", type=float, default=30.0)
    parser.add_argument("--no-reset", action="store_true", help="leave the verified image pending")
    parser.add_argument(
        "--confirm-after-boot",
        action="store_true",
        help="confirm automatically after only an SMP/hash liveness check (not a health check)",
    )
    parser.add_argument(
        "--confirm-running",
        action="store_true",
        help="confirm the active image only if it matches the local --image; never upload",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the current MCUboot image-state and exit; never upload, set state, or reset",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    if min(
        args.request_timeout,
        args.first_upload_timeout,
        args.connect_timeout,
        args.boot_timeout,
    ) <= 0:
        parser.error("all timeout values must be greater than zero")
    if args.no_reset and args.confirm_after_boot:
        parser.error("--no-reset and --confirm-after-boot are mutually exclusive")
    if args.confirm_running and (args.no_reset or args.confirm_after_boot):
        parser.error("--confirm-running cannot be combined with upload/reset options")
    if args.list and (
        args.no_reset
        or args.confirm_after_boot
        or args.confirm_running
    ):
        parser.error("--list cannot be combined with upload/confirm/reset options")

    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    except FlashError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (OSError, TimeoutError) as exc:
        print(f"error: serial/MCUmgr operation failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"error: unexpected MCUmgr failure: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
