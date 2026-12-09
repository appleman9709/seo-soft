"""Offline working-tree source scan. Report paths/pattern IDs, never matched values."""

import json
import re
import subprocess
from pathlib import Path

from seo_optimus_backend.local import LocalServices

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "PRIVATE_KEY": rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "AWS_ACCESS_KEY": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "PROVIDER_KEY": rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b",
    "GOOGLE_API_KEY": rb"\bAIza[0-9A-Za-z_-]{35}\b",
    "GITHUB_TOKEN": (
        rb"\b(?:gh[pousr]_[a-zA-Z0-9]{36,255}|"
        rb"github_pat_[a-zA-Z0-9_]{60,255})\b"
    ),
    "JWT_LITERAL": (
        rb"\beyJ[a-zA-Z0-9_-]{10,}\."
        rb"[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{20,}\b"
    ),
}


def findings(data: bytes, known: tuple[bytes, ...] = ()) -> list[str]:
    result = [name for name, pattern in PATTERNS.items() if re.search(pattern, data)]
    if any(secret and secret in data for secret in known):
        result.append("LOCAL_CREDENTIAL")
    return result


def scan(root: Path = ROOT) -> list[dict[str, object]]:
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
        )
        .decode()
        .split("\0")
    )
    known: tuple[bytes, ...] = ()
    if (root / ".data/compose/garage.env").exists():
        settings = LocalServices(root)
        known = tuple(
            value.encode()
            for value in (
                settings.app_password(),
                settings.control_password(),
                settings.auth_key(),
                settings.postgres_password(),
                settings.redis_password(),
                settings.operator_password_for_setup(),
                *settings.storage_credentials(),
            )
        )
    issues: list[dict[str, object]] = []
    for name in sorted(set(filter(None, paths))):
        path = root / name
        if path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
            issues.append({"path": name, "codes": ["UNSCANNABLE_SOURCE"]})
            continue
        codes = findings(path.read_bytes(), known)
        if codes:
            issues.append({"path": name, "codes": codes})
    return issues


def main() -> None:
    try:
        issues = scan()
    except Exception:
        raise SystemExit("SECRET_SCAN_UNAVAILABLE (values withheld)") from None
    print(
        json.dumps(
            {
                "code": "SECRET_SCAN_FAILED" if issues else "SECRET_SCAN_OK",
                "findings": issues,
            }
        )
    )
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
