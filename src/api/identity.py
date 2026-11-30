"""The single local identity this app runs as.

Accounts, sign-in, sessions and OAuth tokens were removed. Every request is
served as this built-in local user; no credentials are read or required.
"""
from dataclasses import dataclass, field
from typing import Tuple

LOCAL_USER_ID = "local"


@dataclass(frozen=True)
class LocalUser:
    """The one identity the app acts as."""

    user_id: str = LOCAL_USER_ID
    email: str = "local@localhost"
    name: str = "Local User"
    role: str = "admin"
    scopes: Tuple[str, ...] = field(
        default_factory=lambda: (
        "read:products",
        "write:saved",
        "run:recommend",
        "read:evaluate",
        "read:audit",
        "write:crawl",
        "admin:lora",
        "admin:users",
        "user:preferences",
        )
    )


LOCAL_USER = LocalUser()


async def get_local_user() -> LocalUser:
    """Return the local identity. There is nothing to authenticate."""
    return LOCAL_USER
