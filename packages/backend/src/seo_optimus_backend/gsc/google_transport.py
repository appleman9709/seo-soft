"""Fixed HTTPS destinations only. No redirects, proxies, retries or body logging."""

import asyncio
import json
from http.client import HTTPSConnection
from urllib.parse import urlencode

from seo_optimus_backend.gsc.oauth import REVOKE, TOKEN


def _post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
    path = {TOKEN: "/token", REVOKE: "/revoke"}[url]
    connection = HTTPSConnection("oauth2.googleapis.com", timeout=10)
    try:
        connection.request(
            "POST",
            path,
            body=urlencode(form),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response = connection.getresponse()
        if response.status != 200 or url == REVOKE:
            return response.status, {}
        body = response.read(65537)
        if (
            len(body) > 65536
            or response.headers.get_content_type() != "application/json"
        ):
            raise ValueError("GSC_RESPONSE_INVALID")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("GSC_RESPONSE_INVALID")
        return 200, data
    finally:
        connection.close()


async def google_post(url: str, form: dict[str, str]) -> tuple[int, dict[str, object]]:
    return await asyncio.to_thread(_post, url, form)
