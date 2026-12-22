import asyncio
import json
import struct
import unittest

from app.http import start_http_server
from app.rpc import (
    AUTH_NONE,
    PMAP_GETPORT,
    PMAP_IPPROTO_TCP,
    PMAP_PROGRAM,
    PMAP_VERSION,
    RPC_CALL,
    VXI11_CORE_PROGRAM,
    VXI11_CORE_VERSION,
    VXI11_CREATE_LINK,
    VXI11_DEVICE_READ,
    VXI11_DEVICE_WRITE,
    XdrReader,
    read_rpc_record,
    start_vxi11_servers,
    write_rpc_record,
    xdr_bool,
    xdr_opaque,
    xdr_string,
    xdr_uint,
)
from app.scpi import Utg2062x


def rpc_call(xid: int, program: int, version: int, procedure: int, arguments: bytes = b"") -> bytes:
    return (
        xdr_uint(xid)
        + xdr_uint(RPC_CALL)
        + xdr_uint(2)
        + xdr_uint(program)
        + xdr_uint(version)
        + xdr_uint(procedure)
        + xdr_uint(AUTH_NONE)
        + xdr_opaque(b"")
        + xdr_uint(AUTH_NONE)
        + xdr_opaque(b"")
        + arguments
    )


async def send_call(port: int, call: bytes) -> XdrReader:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    await write_rpc_record(writer, call)
    reply = XdrReader(await read_rpc_record(reader))
    reply.uint()  # xid
    reply.uint()  # RPC_REPLY
    reply.uint()  # MSG_ACCEPTED
    reply.uint()  # verifier flavor
    reply.opaque()
    reply.uint()  # SUCCESS
    writer.close()
    await writer.wait_closed()
    return reply


class RpcTests(unittest.TestCase):
    def test_portmapper_and_vxi11_scpi_round_trip(self) -> None:
        async def scenario() -> None:
            servers = await start_vxi11_servers(Utg2062x(), "127.0.0.1", 32111, 32112)
            try:
                port_reply = await send_call(
                    32111,
                    rpc_call(
                        1,
                        PMAP_PROGRAM,
                        PMAP_VERSION,
                        PMAP_GETPORT,
                        xdr_uint(VXI11_CORE_PROGRAM)
                        + xdr_uint(VXI11_CORE_VERSION)
                        + xdr_uint(PMAP_IPPROTO_TCP)
                        + xdr_uint(0),
                    ),
                )
                self.assertEqual(port_reply.uint(), 32112)

                create_reply = await send_call(
                    32112,
                    rpc_call(2, VXI11_CORE_PROGRAM, VXI11_CORE_VERSION, VXI11_CREATE_LINK, xdr_uint(7) + xdr_bool(False) + xdr_uint(0) + xdr_string("inst0")),
                )
                self.assertEqual(create_reply.uint(), 0)
                link_id = create_reply.uint()
                create_reply.uint(); create_reply.uint()

                write_reply = await send_call(
                    32112,
                    rpc_call(3, VXI11_CORE_PROGRAM, VXI11_CORE_VERSION, VXI11_DEVICE_WRITE, xdr_uint(link_id) + xdr_uint(5_000) + xdr_uint(0) + xdr_uint(8) + xdr_opaque(b"*IDN?\n")),
                )
                self.assertEqual(write_reply.uint(), 0)
                self.assertEqual(write_reply.uint(), 6)

                read_reply = await send_call(
                    32112,
                    rpc_call(4, VXI11_CORE_PROGRAM, VXI11_CORE_VERSION, VXI11_DEVICE_READ, xdr_uint(link_id) + xdr_uint(1024) + xdr_uint(5_000) + xdr_uint(0) + xdr_uint(0) + xdr_uint(0)),
                )
                self.assertEqual(read_reply.uint(), 0)
                self.assertEqual(read_reply.uint(), 4)
                self.assertEqual(read_reply.opaque(), b"UNI-T Technologies,UTG2062X,000000001,00.00.01\n")
            finally:
                for server in servers:
                    server.close()
                    await server.wait_closed()

        asyncio.run(scenario())

    def test_front_panel_status_endpoint(self) -> None:
        async def scenario() -> None:
            instrument = Utg2062x(ip_address="172.24.128.21")
            instrument.handle("CHAN1:BASE:FREQ 2500000")
            server = await start_http_server(instrument, "127.0.0.1", 32113)
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", 32113)
                writer.write(b"GET /api/status HTTP/1.1\r\nHost: localhost\r\n\r\n")
                await writer.drain()
                response = await reader.read()
                writer.close()
                await writer.wait_closed()
                headers, body = response.split(b"\r\n\r\n", 1)
                self.assertIn(b"200 OK", headers)
                self.assertEqual(json.loads(body)["channels"]["1"]["frequency_hz"], 2_500_000.0)
            finally:
                server.close()
                await server.wait_closed()

        asyncio.run(scenario())
