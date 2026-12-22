"""Minimal ONC RPC, rpcbind, and VXI-11 implementation for VISA LAN clients."""

from __future__ import annotations

import asyncio
import logging
import struct
from dataclasses import dataclass, field

from app.scpi import Utg2062x

RPC_CALL = 0
RPC_REPLY = 1
MSG_ACCEPTED = 0
SUCCESS = 0
AUTH_NONE = 0
PMAP_PROGRAM = 100000
PMAP_VERSION = 2
PMAP_GETPORT = 3
PMAP_IPPROTO_TCP = 6
VXI11_CORE_PROGRAM = 395183
VXI11_CORE_VERSION = 1
VXI11_CREATE_LINK = 10
VXI11_DEVICE_WRITE = 11
VXI11_DEVICE_READ = 12
VXI11_DEVICE_CLEAR = 15
VXI11_DESTROY_LINK = 23
VXI11_ERROR_NO_ERROR = 0
VXI11_ERROR_INVALID_LINK = 4
VXI11_READ_RESP_END = 4


class XdrReader:
    def __init__(self, data: bytes):
        self.data = data
        self.offset = 0

    def uint(self) -> int:
        value = struct.unpack_from(">I", self.data, self.offset)[0]
        self.offset += 4
        return value

    def boolean(self) -> bool:
        return bool(self.uint())

    def opaque(self) -> bytes:
        length = self.uint()
        value = self.data[self.offset : self.offset + length]
        self.offset += (length + 3) & ~3
        return value

    def string(self) -> str:
        return self.opaque().decode("ascii", errors="replace")

    def auth(self) -> None:
        self.uint()
        self.opaque()


def xdr_uint(value: int) -> bytes:
    return struct.pack(">I", value)


def xdr_bool(value: bool) -> bytes:
    return xdr_uint(1 if value else 0)


def xdr_opaque(value: bytes) -> bytes:
    padding = b"\0" * ((-len(value)) % 4)
    return xdr_uint(len(value)) + value + padding


def xdr_string(value: str) -> bytes:
    return xdr_opaque(value.encode("ascii"))


def rpc_reply(xid: int, result: bytes) -> bytes:
    return xdr_uint(xid) + xdr_uint(RPC_REPLY) + xdr_uint(MSG_ACCEPTED) + xdr_uint(AUTH_NONE) + xdr_opaque(b"") + xdr_uint(SUCCESS) + result


async def read_rpc_record(reader: asyncio.StreamReader) -> bytes:
    chunks: list[bytes] = []
    while True:
        marker = struct.unpack(">I", await reader.readexactly(4))[0]
        last_fragment = bool(marker & 0x80000000)
        length = marker & 0x7FFFFFFF
        chunks.append(await reader.readexactly(length))
        if last_fragment:
            return b"".join(chunks)


async def write_rpc_record(writer: asyncio.StreamWriter, payload: bytes) -> None:
    writer.write(struct.pack(">I", 0x80000000 | len(payload)) + payload)
    await writer.drain()


def parse_call(data: bytes) -> tuple[int, int, int, int, XdrReader]:
    reader = XdrReader(data)
    xid = reader.uint()
    if reader.uint() != RPC_CALL or reader.uint() != 2:
        raise ValueError("unsupported RPC message")
    program, version, procedure = reader.uint(), reader.uint(), reader.uint()
    reader.auth()
    reader.auth()
    return xid, program, version, procedure, reader


@dataclass
class Link:
    pending_responses: bytearray = field(default_factory=bytearray)
    write_buffer: bytearray = field(default_factory=bytearray)


class Vxi11Service:
    def __init__(self, instrument: Utg2062x):
        self.instrument = instrument
        self.links: dict[int, Link] = {}
        self.next_link_id = 1
        self.log = logging.getLogger("utg2062x.vxi11")

    def handle(self, procedure: int, args: XdrReader) -> bytes:
        if procedure == VXI11_CREATE_LINK:
            args.uint(); args.boolean(); args.uint(); device = args.string()
            link_id = self.next_link_id
            self.next_link_id += 1
            self.links[link_id] = Link()
            self.log.info("VXI-11 link %s created for %s", link_id, device)
            return xdr_uint(0) + xdr_uint(link_id) + xdr_uint(0) + xdr_uint(1_048_576)
        if procedure == VXI11_DESTROY_LINK:
            link_id = args.uint()
            self.links.pop(link_id, None)
            self.log.info("VXI-11 link %s destroyed", link_id)
            return xdr_uint(VXI11_ERROR_NO_ERROR)
        if procedure == VXI11_DEVICE_CLEAR:
            link_id = args.uint()
            link = self.links.get(link_id)
            if not link:
                return xdr_uint(VXI11_ERROR_INVALID_LINK)
            link.pending_responses.clear()
            link.write_buffer.clear()
            return xdr_uint(VXI11_ERROR_NO_ERROR)
        if procedure == VXI11_DEVICE_WRITE:
            return self._device_write(args)
        if procedure == VXI11_DEVICE_READ:
            return self._device_read(args)
        self.log.warning("Unsupported VXI-11 procedure: %s", procedure)
        return xdr_uint(VXI11_ERROR_NO_ERROR)

    def _device_write(self, args: XdrReader) -> bytes:
        link_id = args.uint()
        args.uint(); args.uint(); args.uint()
        data = args.opaque()
        link = self.links.get(link_id)
        if not link:
            return xdr_uint(VXI11_ERROR_INVALID_LINK) + xdr_uint(0)
        link.write_buffer.extend(data)
        while b"\n" in link.write_buffer:
            raw, _, remaining = link.write_buffer.partition(b"\n")
            link.write_buffer[:] = remaining
            command = raw.decode("ascii", errors="replace").rstrip("\r")
            self.log.info("SCPI >> %s", command)
            responses = self.instrument.handle(command)
            for response in responses:
                self.log.info("SCPI << %s", response)
                link.pending_responses.extend(response.encode("ascii") + b"\n")
        return xdr_uint(VXI11_ERROR_NO_ERROR) + xdr_uint(len(data))

    def _device_read(self, args: XdrReader) -> bytes:
        link_id = args.uint()
        request_size = args.uint()
        args.uint(); args.uint(); args.uint(); args.uint()
        link = self.links.get(link_id)
        if not link:
            return xdr_uint(VXI11_ERROR_INVALID_LINK) + xdr_uint(0) + xdr_opaque(b"")
        data = bytes(link.pending_responses[:request_size])
        del link.pending_responses[:request_size]
        return xdr_uint(VXI11_ERROR_NO_ERROR) + xdr_uint(VXI11_READ_RESP_END) + xdr_opaque(data)


class RpcTcpServer:
    def __init__(self, handler, name: str):
        self.handler = handler
        self.name = name
        self.log = logging.getLogger(f"utg2062x.{name}")

    async def client_connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        self.log.info("Client connected: %s", peer)
        try:
            while True:
                data = await read_rpc_record(reader)
                xid, program, version, procedure, args = parse_call(data)
                result = self.handler(program, version, procedure, args)
                await write_rpc_record(writer, rpc_reply(xid, result))
        except asyncio.IncompleteReadError:
            pass
        except Exception:
            self.log.exception("RPC connection failed for %s", peer)
        finally:
            writer.close()
            await writer.wait_closed()
            self.log.info("Client disconnected: %s", peer)


async def start_vxi11_servers(instrument: Utg2062x, bind: str, portmapper_port: int, vxi11_port: int) -> list[asyncio.AbstractServer]:
    service = Vxi11Service(instrument)

    def portmapper(program: int, version: int, procedure: int, args: XdrReader) -> bytes:
        if program != PMAP_PROGRAM or version != PMAP_VERSION:
            return xdr_uint(0)
        if procedure == PMAP_GETPORT:
            requested_program, requested_version, protocol, _ = args.uint(), args.uint(), args.uint(), args.uint()
            if (requested_program, requested_version, protocol) == (VXI11_CORE_PROGRAM, VXI11_CORE_VERSION, PMAP_IPPROTO_TCP):
                return xdr_uint(vxi11_port)
        return xdr_uint(0)

    def vxi11(program: int, version: int, procedure: int, args: XdrReader) -> bytes:
        if (program, version) != (VXI11_CORE_PROGRAM, VXI11_CORE_VERSION):
            return xdr_uint(0)
        return service.handle(procedure, args)

    pmap_server = await asyncio.start_server(RpcTcpServer(portmapper, "portmapper").client_connected, bind, portmapper_port)
    vxi_server = await asyncio.start_server(RpcTcpServer(vxi11, "vxi11").client_connected, bind, vxi11_port)
    return [pmap_server, vxi_server]
