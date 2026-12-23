"""Browser-administered host trust. A peer never gets an admin or CLI session."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import math
import secrets
import socket
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket
from nacl.signing import SigningKey
from pydantic import BaseModel, Field, SecretStr

from virthouse.api.access import Access, now, token_admin
from virthouse.history.store import HistoryStore
from virthouse.host.pairing import PATH, Exchange, Identity, check_box, connection, endpoint, frame

log = logging.getLogger(__name__)
router = APIRouter()
admin = APIRouter(prefix="/api/v1/auth/peers", dependencies=[Depends(token_admin)])
LIFETIME = 300
ATTEMPTS = 3


@dataclass
class Session:
    phase: str
    address: str = ""
    code: str = field(default="", repr=False)
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    deadline: float = field(default_factory=lambda: time.monotonic() + LIFETIME)
    attempts: int = ATTEMPTS
    remote: Identity | None = None
    approval: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def public(self):
        return {"id": self.id, "phase": self.phase, "address": self.address,
                "remaining": max(0, math.ceil(self.deadline - time.monotonic())),
                "attempts": self.attempts, "remote": self.remote.public() if self.remote else None}


class Peers:
    """State transitions run on the app event loop. Only approved links persist."""

    def __init__(self, store: Access, history: HistoryStore):
        self.store = store
        self.history = history
        self.active: Session | None = None
        self.notice = ""
        self.timer: asyncio.TimerHandle | None = None
        with store.lock, store.db:
            store.db.executescript("""
                CREATE TABLE IF NOT EXISTS host_identity (
                    id INTEGER PRIMARY KEY CHECK(id=1), seed BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS peers (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, public_key BLOB NOT NULL UNIQUE,
                    address TEXT NOT NULL, link TEXT NOT NULL UNIQUE, paired_at TEXT NOT NULL
                );
            """)
            store.db.execute("INSERT OR IGNORE INTO host_identity VALUES (1, ?)", (bytes(SigningKey.generate()),))
            self.key = SigningKey(store.db.execute("SELECT seed FROM host_identity").fetchone()[0])
        self.local = Identity(bytes(self.key.verify_key), socket.gethostname())

    def audit(self, action, message):
        self.history.record(level="information", action="peer." + action, subject_kind="host",
                            subject_name=self.local.name, message=message)

    def rows(self):
        with self.store.lock:
            return [dict(row) for row in self.store.db.execute(
                "SELECT id,name,address,paired_at FROM peers ORDER BY paired_at DESC")]

    def find(self, *, peer_id=None, link=None):
        with self.store.lock:
            return self.store.db.execute("SELECT * FROM peers WHERE id=? OR link=?", (peer_id, link)).fetchone()

    def begin(self, session):
        if self.active:
            raise HTTPException(409, "Finish or cancel the current pairing first.")
        self.active = session
        self.notice = ""
        self.timer = asyncio.get_running_loop().call_later(LIFETIME, self.stop, session, "Pairing expired.")

    def require(self, session):
        if self.active is not session or time.monotonic() >= session.deadline:
            raise ValueError

    def stop(self, session, message=""):
        if self.active is not session:
            return
        self.timer.cancel()
        self.active = None
        self.notice = message
        session.code = ""
        if session.task and session.task is not asyncio.current_task():
            session.task.cancel()

    async def close(self):
        if self.active:
            session = self.active
            self.stop(session)
            if session.task:
                await asyncio.gather(session.task, return_exceptions=True)

    def save(self, session, link):
        self.require(session)
        peer = session.remote
        with self.store.lock, self.store.db:
            self.store.db.execute("INSERT INTO peers VALUES (?,?,?,?,?,?)",
                                  (peer.id, peer.name, peer.key, session.address, link, now()))
        self.stop(session)
        self.audit("paired", f"Paired with {peer.name} ({peer.id}).")

    async def join(self, session, code):
        try:
            async with connection(session.address) as ws:
                async with asyncio.timeout(12):
                    exchange = Exchange(code, joining=True)
                    await ws.send(exchange.hello)
                    exchange.finish(await ws.recv())
                    await ws.send(exchange.proof(self.key, self.local.name))
                    peer = exchange.verify(await ws.recv(), self.local)
                    if self.find(peer_id=peer.id):
                        self.stop(session, "Already paired. Revoke the existing link before pairing again.")
                        return
                    session.remote = peer
                    session.phase = "waiting"
                exchange.expect(await ws.recv(), b"approved")
                self.require(session)
                session.phase = "finishing"
                async with asyncio.timeout(8):
                    await ws.send(exchange.send(b"accept"))
                    exchange.expect(await ws.recv(), b"saved")
                    self.save(session, exchange.link)
        except Exception:
            self.stop(session, "Pairing failed or was declined. Check the address and code, then try again.")

    async def receive_join(self, ws, hello):
        session = self.active
        if not session or session.phase != "inviting" or session.task:
            return
        self.require(session)
        session.task = asyncio.current_task()
        session.attempts -= 1
        try:
            async with asyncio.timeout(8):
                exchange = Exchange(session.code, joining=False)
                exchange.finish(hello)
                await ws.send_bytes(exchange.hello)
                peer = exchange.verify(await ws.receive_bytes(), self.local)
                self.require(session)
                session.code = ""
                if self.find(peer_id=peer.id):
                    self.stop(session, "Already paired. Revoke the existing link before pairing again.")
                    return
                session.remote = peer
                session.phase = "review"
                session.id = secrets.token_hex(16)
                await ws.send_bytes(exchange.proof(self.key, self.local.name))
            # A disconnected requester must not leave an approvable stale request.
            closed = asyncio.create_task(ws.receive())
            approved = asyncio.create_task(session.approval.wait())
            try:
                await asyncio.wait([closed, approved], return_when=asyncio.FIRST_COMPLETED)
                if closed.done():
                    raise ValueError
            finally:
                closed.cancel()
                approved.cancel()
                await asyncio.gather(closed, approved, return_exceptions=True)
            self.require(session)
            async with asyncio.timeout(8):
                await ws.send_bytes(exchange.send(b"approved"))
                exchange.expect(await ws.receive_bytes(), b"accept")
                self.save(session, exchange.link)
                await ws.send_bytes(exchange.send(b"saved"))
        finally:
            session.task = None
            if session.phase != "inviting":
                self.stop(session, "Pairing interrupted. Start again with a new code.")
            elif not session.attempts:
                self.stop(session, "Too many unsuccessful attempts. Generate a new code.")

    async def answer_check(self, ws, message):
        link = message[1:33]
        row = self.find(link=link.hex())
        if not row or row["address"]:
            return
        box = check_box(self.key, row["public_key"])
        data = box.decrypt(message[33:])
        if len(data) == 65 and data.startswith(b"?" + link):
            await ws.send_bytes(bytes(box.encrypt(b"!" + data[1:])))

    async def check(self, row):
        box = check_box(self.key, row["public_key"])
        challenge = bytes.fromhex(row["link"]) + secrets.token_bytes(32)
        async with asyncio.timeout(8), connection(row["address"]) as ws:
            await ws.send(b"?" + challenge[:32] + box.encrypt(b"?" + challenge))
            reply = box.decrypt(frame(await ws.recv()))
            return reply == b"!" + challenge and self.find(link=row["link"]) is not None


@router.websocket(PATH)
async def peer_link(ws: WebSocket):
    # Machine-only protocol. No session credentials, admin verbs, or browser origins.
    if (ws.headers.get("x-virthouse-peer") != "1"
            or any(h in ws.headers for h in ("origin", "authorization", "cookie"))):
        await ws.close()
        return
    peers = ws.app.state.peers
    await ws.accept()
    try:
        async with asyncio.timeout(5):
            hello = frame(await ws.receive_bytes())
        if hello.startswith(b"A") and len(hello) == 33:
            await peers.receive_join(ws, hello)
        elif hello.startswith(b"D") and len(hello) == 65:
            from virthouse.api.device_link import serve
            await serve(ws, hello)
        elif hello.startswith(b"?"):
            await peers.answer_check(ws, hello)
    except asyncio.CancelledError:
        pass  # Cancelled by the issuer, expiry, or server shutdown.
    except Exception:
        # Never echo wire data, key material or verification errors to the peer.
        log.debug("Peer handshake did not complete.")
    finally:
        try:
            await ws.close()
        except (RuntimeError, OSError):
            pass


class Join(BaseModel):
    address: str = Field(max_length=300)
    code: SecretStr


def service(request: Request, response: Response) -> Peers:
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.peers


@admin.get("")
async def status(peers: Peers = Depends(service)):
    return {"host": peers.local.public(), "peers": peers.rows(), "notice": peers.notice,
            "session": peers.active.public() if peers.active else None}


@admin.post("/invite")
async def invite(peers: Peers = Depends(service)):
    session = Session("inviting", code=f"{secrets.randbelow(10**8):08d}")
    peers.begin(session)
    peers.audit("invite", "Opened a five-minute pairing window.")
    return {"code": session.code, "id": session.id}


@admin.post("/join", status_code=202)
async def join(body: Join, peers: Peers = Depends(service)):
    try:
        address = endpoint(body.address)
    except ValueError:
        raise HTTPException(400, "Enter a host, host:port or HTTP(S) origin.") from None
    code = body.code.get_secret_value().replace("-", "").replace(" ", "")
    if len(code) != 8 or not code.isascii() or not code.isdigit():
        raise HTTPException(400, "Enter the eight-digit pairing code.")
    session = Session("connecting", address=address)
    peers.begin(session)
    session.task = asyncio.create_task(peers.join(session, code))
    return {"id": session.id}


@admin.post("/sessions/{session_id}/{action}", status_code=204)
async def decide(session_id: str, action: str, peers: Peers = Depends(service)):
    session = peers.active
    if not session or session.id != session_id or time.monotonic() >= session.deadline:
        raise HTTPException(409, "Pairing changed or expired. Refresh and try again.")
    if action == "approve" and session.phase == "review":
        session.phase = "finishing"
        session.approval.set()
    elif action == "cancel" and session.phase != "finishing":
        peers.audit("cancel", "Declined pairing request." if session.phase == "review" else "Cancelled pairing.")
        peers.stop(session)
    else:
        raise HTTPException(409, "Action unavailable for this pairing.")


@admin.post("/{peer_id}/check")
async def check(peer_id: str, peers: Peers = Depends(service)):
    row = peers.find(peer_id=peer_id)
    if not row or not row["address"]:
        raise HTTPException(404, "Unknown outgoing peer.")
    try:
        if await peers.check(row):
            return {"verified_at": now()}
    except Exception:
        pass
    raise HTTPException(502, "Could not verify peer. Check connectivity and trust on both hosts.")


@admin.delete("/{peer_id}", status_code=204)
async def revoke(peer_id: str, request: Request, peers: Peers = Depends(service)):
    with peers.store.lock, peers.store.db:
        if not peers.store.db.execute("DELETE FROM peers WHERE id=?", (peer_id,)).rowcount:
            raise HTTPException(404, "Peer no longer exists.")
    state = request.app.state
    state.devices.grant(peer_id, False)
    state.devices.write("DELETE FROM device_routes WHERE peer=?", peer_id)
    await state.jobs.revoke(peer_id)
    peers.audit("revoke", f"Revoked peer {peer_id} on this host.")


router.include_router(admin)
