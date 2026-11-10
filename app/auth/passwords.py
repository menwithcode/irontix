from __future__ import annotations

import logging
import threading

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


log = logging.getLogger(__name__)

_hasher = PasswordHasher()

_HASH_SLOTS = threading.BoundedSemaphore(2)

_PWNED_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"

_OFFLINE_COMMON_PASSWORDS = frozenset({
    "password123!", "password1234!", "password@123", "password#123", "password@1234",
    "p@ssw0rd123", "p@ssword123", "p@ssw0rd@123", "passw0rd123!", "welcome123!",
    "welcome@123", "welcome@1234", "qwerty123!", "qwerty@123", "qwertyuiop1!",
    "admin@12345", "admin@123456", "admin123456!", "letmein123!", "iloveyou123!",
    "iloveyou@123", "changeme123!", "abc123456!", "abcd@123456", "india@12345",
    "india@123456", "monkey123!", "dragon123!", "football123!", "baseball123!",
    "sunshine123!", "princess123!", "superman123!", "master@12345", "test@123456",
    "user@123456", "123456789a!", "1qaz2wsx3edc!", "q1w2e3r4t5!", "asdfghjkl123!",
})

MAX_PASSWORD_LENGTH = 256

DUMMY_PASSWORD_HASH = _hasher.hash("not-a-real-password-timing-safety-constant")


def hash_password(plain: str) -> str:
    with _HASH_SLOTS:
        return _hasher.hash(plain)


def verify_password(stored_hash: str, plain: str) -> bool:
    if len(plain) > MAX_PASSWORD_LENGTH:
        return False
    try:
        with _HASH_SLOTS:
            return _hasher.verify(stored_hash, plain)
    except (VerificationError, InvalidHashError):
        return False


