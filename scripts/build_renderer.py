"""Explicit local operator build, never API/worker startup."""

import json
import os
import subprocess

from seo_optimus_backend.enrichment.renderer import (
    IMAGE_FILE,
    SOURCE,
    docker,
    fingerprint,
    render,
)
from seo_optimus_backend.enrichment.schemas import Limits


def main() -> None:
    IMAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [*docker(), "build", "--quiet", str(SOURCE)],
        capture_output=True,
        text=True,
        timeout=900,
    )
    if result.returncode:
        raise SystemExit("RENDERER_BUILD_FAILED (details withheld)")
    image = result.stdout.strip().splitlines()[-1]
    if not image.startswith("sha256:") or len(image) != 71:
        raise SystemExit("RENDERER_IMAGE_INVALID")
    descriptor = os.open(
        IMAGE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as target:
        os.fchmod(target.fileno(), 0o600)
        json.dump({"image": image, "fingerprint": fingerprint()}, target)
    try:
        probe = render(
            "https://example.com/",
            b"<h1>Synthetic sandbox probe</h1>",
            [],
            Limits(page_timeout_ms=1000, settle_ms=0),
        )
        if probe.error_code or "Synthetic sandbox probe" not in probe.html:
            raise RuntimeError("CAPABILITY_FAILED")
    except Exception:
        IMAGE_FILE.unlink(missing_ok=True)
        raise SystemExit("RENDERER_CAPABILITY_FAILED (details withheld)") from None
    print("RENDERER_IMAGE_READY (sandbox/network-none probe PASS)")


if __name__ == "__main__":
    main()
