"""TCP connect probe."""

from __future__ import annotations

import asyncio
import contextlib


class TcpPortProbe:
    """`is_open` is True only if a TCP connection completes within `timeout`. Sends no data."""

    def __init__(self, timeout: float = 2.0) -> None:
        self.timeout = timeout

    async def is_open(self, ip: str, port: int) -> bool:
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port), timeout=self.timeout
            )
        except (OSError, TimeoutError):
            return False
        writer.close()
        with contextlib.suppress(OSError, TimeoutError):
            await asyncio.wait_for(writer.wait_closed(), timeout=self.timeout)
        return True
