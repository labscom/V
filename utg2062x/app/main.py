from __future__ import annotations

import argparse
import asyncio
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.http import start_http_server
from app.rpc import start_vxi11_servers
from app.scpi import Utg2062x


def configure_logging(log_file: Path, level: str) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)-8s %(name)s %(message)s")
    file_handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logging.basicConfig(level=level, handlers=[file_handler, console_handler])


async def run(args: argparse.Namespace) -> None:
    instrument = Utg2062x(ip_address=args.instrument_ip)
    servers = await start_vxi11_servers(instrument, args.bind, args.portmapper_port, args.vxi11_port)
    servers.append(await start_http_server(instrument, args.bind, args.http_port))
    logging.getLogger("utg2062x").info(
        "UTG2062X ready: VXI-11 at %s (rpcbind TCP/%s, core TCP/%s), panel HTTP/%s",
        args.bind, args.portmapper_port, args.vxi11_port, args.http_port,
    )
    try:
        await asyncio.Future()
    finally:
        for server in servers:
            server.close()
            await server.wait_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description="UTG2062X VXI-11/SCPI emulator")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--instrument-ip", default="10.77.101.21")
    parser.add_argument("--portmapper-port", type=int, default=111)
    parser.add_argument("--vxi11-port", type=int, default=11111)
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--log-file", type=Path, default=Path("logs/utg2062x.log"))
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    configure_logging(args.log_file, args.log_level.upper())
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
