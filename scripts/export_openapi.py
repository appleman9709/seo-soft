"""Deterministic offline export of implemented FastAPI routes only."""

import argparse
import json
from pathlib import Path

from seo_optimus_api.main import create_app
from seo_optimus_backend.config import local_root
from seo_optimus_backend.health import ReadinessMonitor


async def unused_probe() -> None:
    raise RuntimeError("OPENAPI_EXPORT_MUST_NOT_CALL_PROBES")


def render_openapi() -> str:
    app = create_app(ReadinessMonitor({"postgres": unused_probe}))
    return (
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    path = args.output or local_root() / "packages/contracts/schemas/openapi.json"
    result = render_openapi()
    if args.check:
        if not path.is_file() or path.read_text() != result:
            raise SystemExit("OPENAPI_DRIFT")
        print("OPENAPI_CURRENT")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(result)
        print("OPENAPI_EXPORTED")


if __name__ == "__main__":
    main()
