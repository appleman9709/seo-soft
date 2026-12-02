"""Create safe dev config once; never overwrite existing config or credentials."""

import os
from pathlib import Path

from scripts.init_local_infra import main as init_infra
from seo_optimus_backend.config import ConfigurationError, load_settings, local_root

ROOT = Path(__file__).resolve().parents[1]


def configure_environment(root: Path) -> None:
    path = root / ".env"
    if path.is_symlink():
        raise ConfigurationError()
    if not path.exists():
        data = (root / ".env.example").read_bytes()
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
    load_settings(root)


def main() -> None:
    if local_root() != ROOT:
        raise ConfigurationError()
    configure_environment(ROOT)
    init_infra()
    print("LOCAL_CONFIG_READY (existing values preserved)")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("LOCAL_SETUP_FAILED (details withheld)") from None
