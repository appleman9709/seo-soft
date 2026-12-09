"""Local synthetic drill primitives; NEVER accept the application database.

Operator-only pg_dump/restore against UUID test DBs. Runtime gets no backup keys.
Production scheduling/key custody/RPO/RTO acceptance remains a later release gate.
"""

import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker",
    "--context",
    "colima-seo-optimus" if sys.platform == "darwin" else "default",
    "compose",
    "--env-file",
    str(ROOT / ".env"),
    "-f",
    str(ROOT / "infra/compose/compose.yaml"),
    "exec",
    "-T",
    "-u",
    "postgres",
    "postgres",
]
MAX_ARCHIVE = 128 * 1024 * 1024


def disposable(database: str) -> None:
    if not re.fullmatch(
        r"seo_optimus_(?:migration|restore)_test_[0-9a-f]{32}", database
    ):
        raise ValueError("BACKUP_SCOPE_INVALID")


def dump(database: str) -> bytes:
    disposable(database)
    result = subprocess.run(
        [*COMPOSE, "pg_dump", "--format=custom", "--dbname=" + database],
        capture_output=True,
        timeout=30,
        cwd=ROOT,
    )
    if (
        result.returncode
        or not result.stdout.startswith(b"PGDMP")
        or len(result.stdout) > MAX_ARCHIVE
    ):
        raise RuntimeError("BACKUP_DUMP_FAILED")
    return result.stdout


def restore(database: str, archive: bytes) -> None:
    disposable(database)
    if not archive.startswith(b"PGDMP") or len(archive) > MAX_ARCHIVE:
        raise ValueError("BACKUP_ARCHIVE_INVALID")
    result = subprocess.run(
        [*COMPOSE, "pg_restore", "--exit-on-error", "--dbname=" + database],
        input=archive,
        capture_output=True,
        timeout=30,
        cwd=ROOT,
    )
    if result.returncode:
        raise RuntimeError("BACKUP_RESTORE_FAILED")


def seal(path: Path, database: bytes, object_body: bytes) -> bytes:
    if len(database) + len(object_body) > MAX_ARCHIVE:
        raise ValueError("BACKUP_ARCHIVE_LIMIT")
    key, nonce = AESGCM.generate_key(bit_length=256), os.urandom(12)
    payload = json.dumps(
        {
            "database": base64.b64encode(database).decode(),
            "object": base64.b64encode(object_body).decode(),
        }
    ).encode()
    encrypted = nonce + AESGCM(key).encrypt(nonce, payload, b"seo-local-drill-v1")
    # The key stays in memory for this disposable exercise, not next to the file.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(encrypted)
    return key


def unseal(path: Path, key: bytes) -> tuple[bytes, bytes]:
    encrypted = path.read_bytes()
    payload = json.loads(
        AESGCM(key).decrypt(encrypted[:12], encrypted[12:], b"seo-local-drill-v1")
    )
    return base64.b64decode(payload["database"], validate=True), base64.b64decode(
        payload["object"], validate=True
    )
