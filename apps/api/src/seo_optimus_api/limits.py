"""Bound streamed business request bodies before JSON parsing, no body logging."""

import asyncio
from time import monotonic

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size, deadline = 0, monotonic() + 10

        async def limited() -> Message:
            nonlocal size
            try:
                async with asyncio.timeout(max(0, deadline - monotonic())):
                    message = await receive()
            except TimeoutError:
                raise HTTPException(408, "REQUEST_TIMEOUT") from None
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > 65536:
                    raise HTTPException(413, "REQUEST_TOO_LARGE")
            return message

        await self.app(scope, limited if scope["type"] == "http" else receive, send)
