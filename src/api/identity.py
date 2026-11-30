"""The single local identity this app runs as.

Accounts, sign-in, sessions, tokens, roles and scopes were removed. Every
request is served as this built-in local user; no credentials are read.
"""
from dataclasses import dataclass

LOCAL_USER_ID = "local"


@dataclass(frozen=True)
class LocalUser:
    """Owner key for saved data. There is no role or scope to check."""

    user_id: str = LOCAL_USER_ID


LOCAL_USER = LocalUser()


async def get_local_user() -> LocalUser:
    """Return the local identity. There is nothing to authenticate."""
    return LOCAL_USER
