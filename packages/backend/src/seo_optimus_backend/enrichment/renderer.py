"""Offline Chromium in a disposable container; no host-browser fallback."""

import base64
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError

from seo_optimus_backend.crawl import extract, robots
from seo_optimus_backend.crawl.urls import normalize, origin
from seo_optimus_backend.enrichment.psi import EnrichError
from seo_optimus_backend.enrichment.schemas import Limits
from seo_optimus_backend.identity.schemas import Wire
from seo_optimus_backend.safe_fetch import FetchError, Policy

ROOT = Path(__file__).resolve().parents[5]
SOURCE = ROOT / "infra/renderer"
FILES = (
    "Dockerfile",
    "package.json",
    "package-lock.json",
    "runner.mjs",
    "seccomp_profile.json",
)
IMAGE_FILE = ROOT / ".data/runtime/renderer.json"


def fingerprint() -> str:
    value = hashlib.sha256()
    for name in FILES:
        value.update(name.encode() + b"\0" + (SOURCE / name).read_bytes())
    return value.hexdigest()


def docker() -> list[str]:
    return (
        ["docker", "--context", "colima-seo-optimus"]
        if os.uname().sysname == "Darwin"
        else ["docker"]
    )


def command(image: str, name: str) -> list[str]:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image) or not re.fullmatch(
        r"seo-render-[a-f0-9]{32}", name
    ):
        raise EnrichError("JS_IMAGE_INVALID")
    return [
        *docker(),
        "run",
        "--rm",
        "--init",
        "--interactive",
        "--name",
        name,
        "--network",
        "none",
        "--read-only",
        "--user",
        "1000:1000",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "--security-opt",
        "seccomp=" + str(SOURCE / "seccomp_profile.json"),
        "--cpus",
        "1",
        "--memory",
        "512m",
        "--pids-limit",
        "256",
        "--shm-size",
        "128m",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=128m",
        image,
    ]


def image_id() -> str:
    try:
        if IMAGE_FILE.is_symlink() or IMAGE_FILE.stat().st_mode & 0o077:
            raise ValueError
        value = json.loads(IMAGE_FILE.read_text())
        if value["fingerprint"] != fingerprint():
            raise ValueError
        image = str(value["image"])
        command(image, "seo-render-" + "0" * 32)
        return image
    except (OSError, ValueError, KeyError):
        raise EnrichError("JS_RENDERER_UNAVAILABLE") from None


class Rendered(Wire):
    schema_version: int
    html: str
    blocked: int = Field(ge=0, le=100000)
    requests: int = Field(ge=0, le=100000)
    script_errors: int = Field(ge=0, le=100000)
    error_code: str | None
    sandbox: bool


def render(
    url: str, body: bytes, assets: list[dict[str, str]], limits: Limits
) -> Rendered:
    payload = json.dumps(
        {
            "schema_version": 1,
            "url": url,
            "body": base64.b64encode(body).decode(),
            "assets": assets,
            "timeout_ms": limits.page_timeout_ms,
            "settle_ms": limits.settle_ms,
        }
    ).encode()
    if len(payload) > 8388608:
        raise EnrichError("JS_INPUT_LIMIT")
    name = "seo-render-" + uuid4().hex
    args = command(image_id(), name)
    try:
        result = subprocess.run(args, input=payload, capture_output=True, timeout=18)
        if result.returncode == 2:
            raise EnrichError("JS_TIMEOUT")
        if result.returncode or len(result.stdout) > 4194304:
            raise EnrichError("JS_RENDER_FAILED")
        value = Rendered.model_validate_json(result.stdout)
        if (
            value.schema_version != 1
            or not value.sandbox
            or len(value.html.encode()) > 2097152
        ):
            raise EnrichError("JS_INVALID_RESULT")
        if value.error_code not in {
            None,
            "JS_TIMEOUT",
            "JS_RESOURCE_BLOCKED",
            "JS_SCRIPT_ERROR",
            "JS_NAVIGATION_BLOCKED",
        }:
            raise EnrichError("JS_INVALID_RESULT")
        return value
    except subprocess.TimeoutExpired:
        raise EnrichError("JS_TIMEOUT") from None
    except (OSError, ValidationError):
        raise EnrichError("JS_RENDER_FAILED") from None
    finally:
        try:
            subprocess.run(
                [*docker(), "rm", "--force", name], capture_output=True, timeout=5
            )
        except (OSError, subprocess.TimeoutExpired):
            pass  # Node watchdog bounds lifetime too; --rm cleans the container.


def fixture_assets(url: str, robot_text: str) -> list[dict[str, str]]:
    # Closed server registry. No public relay or browser DNS in T07.
    policy = Policy(frozenset({"example.com"}))
    policy.target(normalize(url))
    target = normalize("/assets/enrich.js", url)
    if not robots.parse(robot_text).allowed(target) or origin(target) != origin(url):
        return []
    script = (
        b"document.title='Synthetic rendered page';"
        b"const h=document.createElement('h2');"
        b"h.textContent='Content added by JavaScript';"
        b"document.body.append(h);"
    )
    return [
        {
            "url": target,
            "content_type": "application/javascript",
            "body": base64.b64encode(script).decode(),
        }
    ]


def observations(rendered: Rendered) -> tuple[dict[str, object], bytes]:
    try:
        body = rendered.html.encode()
        parsed, links = extract.html(body, "text/html; charset=utf-8")
        parsed.update(
            {
                "render_mode": "rendered",
                "links": links,
                "blocked_resources": rendered.blocked,
                "requests": rendered.requests,
                "script_errors": rendered.script_errors,
            }
        )
        return parsed, body
    except (FetchError, ValueError):
        raise EnrichError("JS_EXTRACTION_FAILED") from None
