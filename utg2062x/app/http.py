"""Small read-only HTTP server for the virtual front panel."""

from __future__ import annotations

import asyncio
import json
import logging
from importlib.resources import files

from app.scpi import Utg2062x


CONTENT_TYPES = {
    "/": "text/html; charset=utf-8",
    "/index.html": "text/html; charset=utf-8",
    "/api/status": "application/json; charset=utf-8",
    "/api/health": "application/json; charset=utf-8",
}


async def start_http_server(instrument: Utg2062x, bind: str, port: int) -> asyncio.AbstractServer:
    log = logging.getLogger("utg2062x.http")
    panel = files("app.static").joinpath("index.html").read_bytes()

    async def client_connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        try:
            request_line = await reader.readline()
            parts = request_line.decode("ascii", errors="replace").strip().split()
            while await reader.readline() not in {b"\r\n", b"\n", b""}:
                pass
            if len(parts) != 3 or parts[0] != "GET":
                await _respond(writer, 405, b'{"error":"GET required"}', "application/json; charset=utf-8")
                return
            path = parts[1].split("?", 1)[0]
            if path not in CONTENT_TYPES:
                await _respond(writer, 404, b"Not found", "text/plain; charset=utf-8")
                return
            if path == "/api/status":
                body = json.dumps(instrument.status(), separators=(",", ":")).encode("utf-8")
            elif path == "/api/health":
                body = b'{"status":"online"}'
            else:
                body = panel
            await _respond(writer, 200, body, CONTENT_TYPES[path])
        except Exception:
            log.exception("HTTP connection failed for %s", peer)
        finally:
            writer.close()
            await writer.wait_closed()

    return await asyncio.start_server(client_connected, bind, port)


async def _respond(writer: asyncio.StreamWriter, status: int, body: bytes, content_type: str) -> None:
    reason = {200: "OK", 404: "Not Found", 405: "Method Not Allowed"}[status]
    writer.write(
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n".encode("ascii")
        + body
    )
    await writer.drain()
