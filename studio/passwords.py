from __future__ import annotations

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# Interactive Argon2id parameters for the single Studio worker.
# They stay below the library's 64 MiB default so login remains responsive on the studio host.
_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, hash_len=16, salt_len=16, type=Type.ID)


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return bool(_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
