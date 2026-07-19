#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate and validate the ART-Pi2 firmware signing key pair."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Sequence

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


class SigningKeyError(RuntimeError):
    """A signing key is missing, unsafe, or incompatible."""


def _read(path: Path, description: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise SigningKeyError(f"cannot read {description} {path}: {exc}") from exc


def load_private_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """Load an unencrypted ECDSA P-256 private key."""
    try:
        key = serialization.load_pem_private_key(_read(path, "private key"), password=None)
    except (TypeError, ValueError) as exc:
        raise SigningKeyError(
            f"{path} is not an unencrypted PEM private key usable by the build"
        ) from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise SigningKeyError(f"{path} is not an ECDSA P-256 private key")
    return key


def load_public_key(path: Path) -> ec.EllipticCurvePublicKey:
    """Load an ECDSA P-256 public key."""
    try:
        key = serialization.load_pem_public_key(_read(path, "public key"))
    except (TypeError, ValueError) as exc:
        raise SigningKeyError(f"{path} is not a valid PEM public key") from exc
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(
        key.curve, ec.SECP256R1
    ):
        raise SigningKeyError(f"{path} is not an ECDSA P-256 public key")
    return key


def validate_key_pair(private_path: Path, public_path: Path) -> None:
    """Fail unless the two files are a safe, matching P-256 key pair."""
    private_key = load_private_key(private_path)
    public_key = load_public_key(public_path)
    if private_key.public_key().public_numbers() != public_key.public_numbers():
        raise SigningKeyError(
            f"private key {private_path} does not match trusted public key {public_path}"
        )

    if os.name == "posix":
        try:
            mode = private_path.stat().st_mode & 0o777
        except OSError as exc:
            raise SigningKeyError(f"cannot stat private key {private_path}: {exc}") from exc
        if mode & 0o077:
            raise SigningKeyError(
                f"private key {private_path} has unsafe permissions {mode:04o}; "
                "run chmod 600 on it"
            )


def _write_new(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(path, flags, mode)
    except OSError as exc:
        raise SigningKeyError(f"cannot create {path}: {exc}") from exc
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def generate_key_pair(private_path: Path, public_path: Path) -> None:
    """Create a new P-256 private key and its distributable public key."""
    if private_path.resolve() == public_path.resolve():
        raise SigningKeyError("private and public key paths must be different")
    if private_path.exists() or public_path.exists():
        raise SigningKeyError("refusing to overwrite an existing private or public key")

    private_key = ec.generate_private_key(ec.SECP256R1())
    private_data = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_data = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    _write_new(private_path, private_data, 0o600)
    try:
        _write_new(public_path, public_data, 0o644)
    except Exception:
        private_path.unlink(missing_ok=True)
        raise


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage the ART-Pi2 ECDSA P-256 firmware signing key"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("generate", "check"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("--private-key", type=Path, required=True)
        subparser.add_argument("--public-key", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        if args.command == "generate":
            generate_key_pair(args.private_key, args.public_key)
            print(f"Generated private key: {args.private_key}")
            print(f"Generated public key:  {args.public_key}")
        else:
            validate_key_pair(args.private_key, args.public_key)
            print("Signing key pair is valid (ECDSA P-256)")
    except SigningKeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
