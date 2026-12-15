from typing import List, Optional

from cryptography.fernet import Fernet, MultiFernet

from settings.application import require_aes_hex_key, settings
from settings.shipped_secrets import fernet_members


def _members(key) -> List[str]:
    text = key.decode() if isinstance(key, (bytes, bytearray)) else key
    return fernet_members(text) if isinstance(text, str) else []


def _first_member(key):
    members = _members(key)
    return members[0] if members else key


class Crypto(Fernet):
    """One Fernet key, or a ring of two ("<current>,<previous>", the stack's
    AUTH_AES_HEX_KEY during a rotation, docs/auth-key-rotation.md): everything
    is encrypted with the first key, a value sealed with either is read."""

    # cryptography 51 builds a Fernet in ``__new__`` (a native class) and has no
    # ``__init__`` of its own; up to 50 it was the other way round. The first key
    # goes to whichever the installed version has (as in common/configs/crypto.py).
    _NATIVE = Fernet.__new__ is not object.__new__

    def __new__(cls, key):
        if cls._NATIVE:
            return super().__new__(cls, _first_member(key))
        return super().__new__(cls)

    def __init__(self, key):
        if not self._NATIVE:
            super().__init__(_first_member(key))
        self._ring = MultiFernet([Fernet(member) for member in (_members(key) or [key])])

    def encrypt(self, data: str) -> str:
        return self._ring.encrypt(data.encode()).decode()

    def decrypt(self, token: str, ttl: Optional[int] = None) -> str:
        return self._ring.decrypt(token, ttl).decode()


require_aes_hex_key()
crypto = Crypto(settings.aes_hex_key)
