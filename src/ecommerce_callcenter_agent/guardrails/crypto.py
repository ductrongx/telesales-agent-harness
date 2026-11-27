"""Envelope encryption for the PII vault: a KEK outside SQLite, a DEK per subject.

Three rules decide everything here. The key never lives in the database it protects, so
a stolen ``chat.sqlite3`` is not a stolen customer list. Every subject gets its own data
key, so erasing one customer can be done by destroying one key's rows without touching
another's. And nothing ever falls back to plaintext: a missing or wrong key raises, and
the callers turn that into ``[thông tin đã ẩn]`` or a refused write.
"""
from __future__ import annotations

import base64
import hmac
import logging
import os
import stat
from hashlib import sha256
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger("uvicorn.error")

#: Env var holding the base64 key-encryption key. Set this in production.
KEK_ENV = "PII_VAULT_KEK"
#: Env var naming the current KEK generation, recorded per subject so a rotation can
#: rewrap the data keys it finds instead of guessing which key sealed them.
VERSION_ENV = "PII_VAULT_KEK_VERSION"

_NONCE = 12
_KEY = 32
#: Warned about once per process, like the CRM overlay salt.
_warned_generated_kek = False


class VaultKeyError(RuntimeError):
    """The vault cannot be opened or written. Never recoverable by storing plaintext."""


def _decode(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError) as exc:
        raise VaultKeyError(f"{KEK_ENV} is not valid base64") from exc
    if len(key) != _KEY:
        raise VaultKeyError(f"{KEK_ENV} must decode to {_KEY} bytes")
    return key


def _from_file(path: Path) -> bytes:
    """A development KEK beside the database, created once with owner-only permissions.

    Production sets :data:`KEK_ENV`. Without it the process still must not write
    plaintext, and it must still be able to read back what it wrote after a restart, so
    the key is generated and kept outside the database rather than inside it.
    """
    global _warned_generated_kek
    if path.exists():
        return _decode(path.read_text(encoding="utf-8").strip())
    key = base64.b64encode(os.urandom(_KEY)).decode("ascii")
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IRUSR | stat.S_IWUSR)
    try:
        os.write(handle, key.encode("ascii"))
    finally:
        os.close(handle)
    if not _warned_generated_kek:
        logger.warning("PII vault: no %s set, so a development key was written to %s. "
                       "Keep that file with the database (without it the stored history "
                       "can no longer be read) and set %s in production.",
                       KEK_ENV, path, KEK_ENV)
        _warned_generated_kek = True
    return _decode(key)


class VaultKeys:
    """The KEK, the lookup key derived from it, and the generation label they carry."""

    def __init__(self, *, key_file: Path | None = None) -> None:
        configured = os.getenv(KEK_ENV, "").strip()
        if configured:
            self._kek = _decode(configured)
        elif key_file is not None:
            self._kek = _from_file(key_file)
        else:
            # An in-memory database: the key lives and dies with the process, which is
            # the right lifetime for a store that does the same.
            self._kek = os.urandom(_KEY)
        self.version = os.getenv(VERSION_ENV, "").strip() or "1"
        # A separate purpose-bound key for the equality index. The lookup value is a
        # keyed MAC rather than a bare digest so that a leaked index cannot be attacked
        # with a dictionary of phone numbers.
        self._lookup = hmac.new(self._kek, b"pii-vault/lookup/v1", sha256).digest()

    def lookup(self, subject_id: str, value: str, kind: str) -> str:
        """A stable, subject-scoped handle for one value, for dedupe without decryption.

        Scoped to the subject on purpose: the same phone number held by two different
        subjects must not share an index entry, or one customer's token would be reused
        to describe another's data.
        """
        message = f"{subject_id}\x00{kind}\x00{value}".encode("utf-8")
        return hmac.new(self._lookup, message, sha256).hexdigest()

    def new_dek(self) -> bytes:
        return os.urandom(_KEY)

    def wrap(self, dek: bytes) -> bytes:
        nonce = os.urandom(_NONCE)
        return nonce + AESGCM(self._kek).encrypt(nonce, dek, b"pii-vault/dek")

    def unwrap(self, wrapped: bytes, version: str) -> bytes:
        if version != self.version:
            raise VaultKeyError(
                f"subject sealed with KEK version {version}, process holds {self.version}")
        try:
            return AESGCM(self._kek).decrypt(wrapped[:_NONCE], wrapped[_NONCE:], b"pii-vault/dek")
        except InvalidTag as exc:
            raise VaultKeyError("the configured KEK does not open this subject") from exc

    def rewrap(self, wrapped: bytes, version: str, *, kek: bytes) -> bytes:
        """Rewrap a data key held under an older KEK, for rotation."""
        try:
            dek = AESGCM(kek).decrypt(wrapped[:_NONCE], wrapped[_NONCE:], b"pii-vault/dek")
        except InvalidTag as exc:
            raise VaultKeyError("the supplied previous KEK does not open this subject") from exc
        del version
        return self.wrap(dek)


def _aad(subject_id: str, token: str, kind: str) -> bytes:
    """Bind a ciphertext to where it sits, so a moved row cannot be decrypted."""
    return f"{subject_id}\x00{token}\x00{kind}".encode("utf-8")


def seal(dek: bytes, value: str, *, subject_id: str, token: str, kind: str) -> bytes:
    nonce = os.urandom(_NONCE)
    sealed = AESGCM(dek).encrypt(nonce, value.encode("utf-8"), _aad(subject_id, token, kind))
    return nonce + sealed


def unseal(dek: bytes, blob: bytes, *, subject_id: str, token: str, kind: str) -> str:
    try:
        opened = AESGCM(dek).decrypt(
            blob[:_NONCE], blob[_NONCE:], _aad(subject_id, token, kind))
    except InvalidTag as exc:
        raise VaultKeyError(f"{token} does not belong to this subject or key") from exc
    return opened.decode("utf-8")
