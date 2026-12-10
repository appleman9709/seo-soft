"""Explicit online audit of locked public package metadata only; fail closed."""

import json
import re
import subprocess
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def python_queries(root: Path = ROOT) -> list[dict[str, object]]:
    lock = tomllib.loads((root / "uv.lock").read_text())
    if any(
        row["source"].get("registry") not in {None, "https://pypi.org/simple"}
        for row in lock["package"]
    ):
        raise ValueError("Unscanned registry")
    return [
        {
            "package": {"name": row["name"], "ecosystem": "PyPI"},
            "version": row["version"],
        }
        for row in lock["package"]
        if row["source"].get("registry") == "https://pypi.org/simple"
    ]


def audit_python() -> list[str]:
    queries = python_queries()
    if not queries:
        raise ValueError("Empty Python scan")
    ids: list[str] = []
    for offset in range(0, len(queries), 50):
        request = urllib.request.Request(
            "https://api.osv.dev/v1/querybatch",
            data=json.dumps({"queries": queries[offset : offset + 50]}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # This fixed operator endpoint is unrelated to untrusted crawl URLs.
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.load(response)
        rows = result["results"]
        if len(rows) != len(queries[offset : offset + 50]):
            raise ValueError("Incomplete scan")
        for row in rows:
            for vulnerability in row.get("vulns", []):
                identity = vulnerability["id"]
                if not isinstance(identity, str) or not re.fullmatch(
                    r"[A-Za-z0-9.-]{1,120}", identity
                ):
                    raise ValueError("Invalid advisory")
                ids.append(identity)
    return sorted(set(ids))


def audit_node(root: Path = ROOT) -> dict[str, int]:
    result = subprocess.run(
        ["pnpm", "audit", "--json"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode not in (0, 1) or "{" not in result.stdout:
        raise ValueError("Node audit unavailable")
    value = json.loads(result.stdout[result.stdout.index("{") :])
    if value["metadata"].get("totalDependencies", 0) <= 0:
        raise ValueError("Empty Node scan")
    counts = value["metadata"]["vulnerabilities"]
    if not isinstance(counts, dict) or any(
        not isinstance(n, int) or n < 0 for n in counts.values()
    ):
        raise ValueError("Invalid audit result")
    return {str(k): int(v) for k, v in counts.items()}


def main() -> None:
    try:
        python, node = audit_python(), audit_node()
        result = subprocess.run(
            ["npm", "audit", "--json", "--package-lock-only"],
            cwd=ROOT / "infra/renderer",
            capture_output=True,
            text=True,
            timeout=90,
        )
        if result.returncode not in (0, 1):
            raise ValueError("Renderer audit unavailable")
        renderer = json.loads(result.stdout)["metadata"]["vulnerabilities"]
        if not isinstance(renderer, dict) or any(
            not isinstance(n, int) or n < 0 for n in renderer.values()
        ):
            raise ValueError("Invalid renderer audit")
    except Exception:
        raise SystemExit("DEPENDENCY_AUDIT_UNAVAILABLE (details withheld)") from None
    # No automatic allowlist or severity guesses; any advisory blocks this gate.
    failed = bool(python) or any(node.values()) or any(renderer.values())
    print(
        json.dumps(
            {
                "code": "DEPENDENCY_AUDIT_FAILED" if failed else "DEPENDENCY_AUDIT_OK",
                "python_advisory_ids": python,
                "node_counts": node,
                "renderer_counts": renderer,
            }
        )
    )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
