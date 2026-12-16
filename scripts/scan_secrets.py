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


def local_credentials(root: Path) -> tuple[bytes, ...]:
    """Scan credentials that exist at this setup phase; validate each private file.

    `make setup` creates Compose credentials. Runtime role/auth credentials are
    created later by migration; their absence before that step is expected.
    Existing malformed, insecure or symlinked files still fail closed.
    """
    paths = (
        ("runtime/app_password", "app_password"),
        ("runtime/control_password", "control_password"),
        ("runtime/auth_key", "auth_key"),
        ("runtime/postgres_password", "postgres_password"),
        ("compose/redis_password", "redis_password"),
        ("compose/postgres_password", "operator_password_for_setup"),
    )
    settings: LocalServices | None = None
    values: list[bytes] = []
    for relative, method in paths:
        path = root / ".data" / relative
        if path.exists() or path.is_symlink():
            settings = settings or LocalServices(root)
            values.append(getattr(settings, method)().encode())
    rpc = root / ".data/compose/garage_rpc_secret"
    if rpc.exists() or rpc.is_symlink():
        settings = settings or LocalServices(root)
        values.append(settings._password("compose/garage_rpc_secret").encode())
    garage = root / ".data/compose/garage.env"
    if garage.exists() or garage.is_symlink():
        settings = settings or LocalServices(root)
        values.extend(value.encode() for value in settings.storage_credentials())
    runtime = root / ".data/runtime"
    if runtime.exists() or runtime.is_symlink():
        settings = settings or LocalServices(root)
        runtime = settings._private_path("runtime")
        for path in (runtime / "gsc_key", *runtime.glob("gsc_grant_key_*")):
            if path.exists() or path.is_symlink():
                values.append(settings._password("runtime/" + path.name).encode())
        oauth = runtime / "gsc_client_secret"
        if oauth.exists() or oauth.is_symlink():
            values.append(
                settings._read_private("runtime/gsc_client_secret").strip().encode()
            )
        session = runtime / "gsc_aws_session"
        if session.exists() or session.is_symlink():
            values.extend(item.encode() for item in settings.kms_credentials())
    return tuple(values)


def scan(root: Path = ROOT) -> list[dict[str, object]]:
    paths = (
        subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
        )
        .decode()
        .split("\0")
    )
    known = local_credentials(root)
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
