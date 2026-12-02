"""Observe app teardown without stopping or modifying any process."""

import socket
import time

from seo_optimus_backend.local import LocalServices
from seo_optimus_worker.health import is_alive


def apps_stopped(settings: LocalServices) -> bool:
    if is_alive(settings):
        return False
    for port in (settings.config.api_port, settings.config.web_port):
        with socket.socket() as connection:
            connection.settimeout(0.2)
            if connection.connect_ex(("127.0.0.1", port)) == 0:
                return False
    return True


def main() -> None:
    settings = LocalServices()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if apps_stopped(settings):
            print("LOCAL_APPS_STOPPED")
            return
        time.sleep(0.1)
    raise SystemExit("LOCAL_APP_CLEANUP_FAILED")


if __name__ == "__main__":
    main()
