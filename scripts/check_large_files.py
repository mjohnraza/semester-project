"""Fail if staged files exceed a size threshold.

Use as a git pre-commit hook or CI check to keep model weights out of Git.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MAX_BYTES = 1_000_000


def staged_files() -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [line for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    too_large = []
    for name in staged_files():
        path = Path(name)
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            too_large.append((name, path.stat().st_size))
    if too_large:
        print("Refusing to commit files larger than 1 MB:")
        for name, size in too_large:
            print(f"  {name} ({size} bytes)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""