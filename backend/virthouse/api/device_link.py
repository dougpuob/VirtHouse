"""One bounded device operation per authenticated peer connection."""
import asyncio
import json
import secrets

from fastapi import HTTPException
from nacl.public import Box

from virthouse.host.pairing import check_box, connection
from virthouse.vm.errors import VmError
from virthouse.api.remote import MAX_DURATION, MAX_TRANSFER

CHUNK = 64 * 1024
MAX_REPLY = 2 * MAX_TRANSFER + 5


class Channel:
    """Both challenges, direction and sequence bind frames to this exchange."""

    def __init__(self, box: Box, context, send, receive, server=False):
        self.box, self.send, self.receive = box, send, receive
        self.outgoing = context + (b"reply" if server else b"request")
        self.incoming = context + (b"request" if server else b"reply")
        self.sent = self.received = 0

    async def write(self, data: bytes):
        prefix = self.outgoing + self.sent.to_bytes(8, "big")
        self.sent += 1
        await self.send(bytes(self.box.encrypt(prefix + data)))

    async def read(self):
        raw = await self.receive()
        if not isinstance(raw, bytes) or len(raw) > CHUNK + 256:
            raise ValueError
        data = self.box.decrypt(raw)
        prefix = self.incoming + self.received.to_bytes(8, "big")
        if not data.startswith(prefix):
            raise ValueError
        self.received += 1
        return data[len(prefix):]

    async def write_bytes(self, data):
        for pos in range(0, len(data), CHUNK):
            await self.write(data[pos:pos + CHUNK])

    async def chunks(self, maximum):
        while chunk := await self.read():
            maximum -= len(chunk)
            if maximum < 0:
                raise HTTPException(413, "Peer transfer exceeds limit.")
            yield chunk


async def call(state, peer_id, request, stream=None):
    row = state.peers.find(peer_id=peer_id)
    routes = dict(state.devices.rows("SELECT * FROM device_routes"))
    address = routes.get(peer_id) or (row and row["address"])
    if not row or not address:
        raise HTTPException(404, "No route to this paired host.")
    box = check_box(state.peers.key, row["public_key"])
    hello = b"D" + bytes.fromhex(row["link"]) + secrets.token_bytes(32)
    op = request["op"]
    limit = {"worker": MAX_DURATION + 45, "list": 5, "cancel": 5}.get(op, 30)
    try:
        async with asyncio.timeout(limit), connection(address, max_size=CHUNK + 256) as ws:
            await ws.send(hello)
            context = box.decrypt(await ws.recv())
            if len(context) != len(hello) + 32 or not context.startswith(hello):
                raise ValueError
            if not state.peers.find(link=row["link"]):
                raise HTTPException(403, "Pairing revoked.")
            channel = Channel(box, context, ws.send, ws.recv)
            await channel.write(json.dumps(request).encode())
            if stream is not None:
                remaining = MAX_TRANSFER
                async for chunk in stream:
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise HTTPException(413, "Upload exceeds 256 MiB.")
                    await channel.write_bytes(chunk)
                await channel.write(b"")
            status = int.from_bytes(await channel.read(), "big")
            data = bytearray()
            async for chunk in channel.chunks(MAX_REPLY if op == "worker" else 2**20):
                data.extend(chunk)
            if not state.peers.find(link=row["link"]):
                raise HTTPException(403, "Pairing revoked.")
            if status != 200:
                raise HTTPException(status if 400 <= status <= 599 else 502, data[:512].decode())
            return bytes(data) if op == "worker" else json.loads(data)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "Peer unreachable or connection interrupted. Check target status before retrying.") from exc


async def serve(ws, hello):
    from virthouse.api.devices import dispatch
    state = ws.app.state
    link = hello[1:33].hex()
    row = state.peers.find(link=link)
    if not row:
        return
    box = check_box(state.peers.key, row["public_key"])
    context = hello + secrets.token_bytes(32)
    channel = Channel(box, context, ws.send_bytes, ws.receive_bytes, server=True)
    async with asyncio.timeout(8):
        await ws.send_bytes(bytes(box.encrypt(context)))
        request = json.loads(await channel.read())
    if not state.peers.find(link=link):
        return
    async with asyncio.timeout(MAX_DURATION + 45):
        try:
            if not state.devices.granted(row["id"]):
                raise HTTPException(403, "Device sharing is disabled on the target.")
            result = await dispatch(state, row, request, channel.chunks(MAX_TRANSFER))
            body = result if isinstance(result, bytes) else json.dumps(result).encode()
            status = 200
        except HTTPException as exc:
            status, body = exc.status_code, str(exc.detail).encode()
        except VmError:
            status, body = 409, b"Target VM launch failed. Check capacity and target history."
        except (ValueError, TypeError, KeyError):
            status, body = 400, b"Invalid device request."
        if not state.peers.find(link=link):
            return
        await channel.write(status.to_bytes(2, "big"))
        await channel.write_bytes(body)
        await channel.write(b"")
