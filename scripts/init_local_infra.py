"""Generate local-only credentials once; never print or silently rotate them."""

import hashlib
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / ".data" / "compose"
FILES = (
    "postgres_password",
    "redis_password",
    "redis.acl",
    "garage_rpc_secret",
    "garage.env",
)


def main() -> None:
    if DIRECTORY.parent.is_symlink() or DIRECTORY.is_symlink():
        raise SystemExit("Credential directory must not be a symlink")
    if DIRECTORY.exists():
        if DIRECTORY.stat().st_mode & 0o077:
            raise SystemExit("Local credential directory must have mode 0700")
        for name in FILES:
            path = DIRECTORY / name
            if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
                raise SystemExit(
                    "Incomplete or insecure local credentials; restore the original "
                    "files with mode 0600. Do not rotate credentials over "
                    "existing data."
                )
        print("Local credentials already exist; unchanged.")
        return
    DIRECTORY.parent.mkdir(mode=0o700, exist_ok=True)
    DIRECTORY.mkdir(mode=0o700)
    redis_password = secrets.token_hex(32)
    redis_hash = hashlib.sha256(redis_password.encode()).hexdigest()
    values = {
        "postgres_password": secrets.token_hex(32),
        "redis_password": redis_password,
        "redis.acl": f"user default on #{redis_hash} ~* &* +@all",
        "garage_rpc_secret": secrets.token_hex(32),
        "garage.env": (
            f"GARAGE_DEFAULT_ACCESS_KEY=GK{secrets.token_hex(16)}\n"
            f"GARAGE_DEFAULT_SECRET_KEY={secrets.token_hex(32)}\n"
            "GARAGE_DEFAULT_BUCKET=seo-optimus-local"
        ),
    }
    for name, value in values.items():
        path = DIRECTORY / name
        # Opening with mode 0600 avoids even a brief world-readable secret file.
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(value + "\n")
    print("Created local credentials in .data/compose (ignored; keep with volumes).")


if __name__ == "__main__":
    main()
