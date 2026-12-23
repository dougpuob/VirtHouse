"""Wire format for one WebSocket per pairing or identity check.

SPAKE2 A is the joining host, B is the invitation issuer. Each side confirms
the shared key by opening a role-specific SecretBox message. Ed25519 proofs
bind the persistent host keys to this exchange. The host-to-host protocol never transmits the code.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from nacl.public import Box
from nacl.secret import SecretBox
from nacl.signing import SigningKey, VerifyKey
from spake2 import SPAKE2_A, SPAKE2_B
from websockets.asyncio.client import connect

PATH = "/api/v1/peer-link"
PROTOCOL = b"virthouse/pair/v1/"
JOIN = b"join"
INVITE = b"invite"


class DirectConnection(connect):
    def process_redirect(self, exc):
        # A redirect would change the administrator-selected peer.
        return exc


def endpoint(address: str) -> str:
    """Accept only a host and optional port, or an HTTP(S) origin."""
    raw = address.strip()
    if not raw or not re.fullmatch(r"[a-zA-Z0-9.\[\]:/-]+", raw):
        raise ValueError
    bare = "://" not in raw
    url = urlsplit("http://" + raw if bare else raw)
    if (url.scheme not in {"http", "https"} or url.path not in ("", "/")
            or url.netloc.endswith(":") or not url.hostname or url.port == 0):
        raise ValueError
    host = url.hostname
    if ":" in host:
        host = f"[{host}]"
    port = url.port or (8080 if bare else None)
    return f"{url.scheme}://{host}" + (f":{port}" if port else "")


def connection(origin: str, *, max_size=1024):
    return DirectConnection("ws" + origin[4:] + PATH, proxy=None, compression=None,
                            max_size=max_size, open_timeout=5, close_timeout=1,
                            additional_headers={"X-VirtHouse-Peer": "1"})


def frame(data: bytes) -> bytes:
    if not isinstance(data, bytes) or not 1 <= len(data) <= 1024:
        raise ValueError
    return data


@dataclass(frozen=True)
class Identity:
    key: bytes
    name: str

    @property
    def id(self):
        return hashlib.sha256(self.key).hexdigest()

    def public(self):
        return {"id": self.id, "name": self.name}


class Exchange:
    def __init__(self, code: str, joining: bool):
        self.role, self.other = (JOIN, INVITE) if joining else (INVITE, JOIN)
        side = SPAKE2_A if joining else SPAKE2_B
        self.pake = side(code.encode("ascii"), idA=PROTOCOL + JOIN, idB=PROTOCOL + INVITE)
        self.hello = self.pake.start()

    def finish(self, remote: bytes):
        if len(frame(remote)) != 33:
            raise ValueError
        self.box = SecretBox(self.pake.finish(remote))
        self.transcript = PROTOCOL + (self.hello + remote if self.role == JOIN else remote + self.hello)
        self.link = hashlib.sha256(self.transcript).hexdigest()

    def proof(self, key: SigningKey, name: str) -> bytes:
        payload = self.transcript + self.role + name.encode("utf-8")
        return bytes(self.box.encrypt(bytes(key.verify_key) + key.sign(payload)))

    def verify(self, message: bytes, local: Identity) -> Identity:
        data = self.box.decrypt(frame(message))
        key = VerifyKey(data[:32])
        payload = key.verify(data[32:])
        prefix = self.transcript + self.other
        if not payload.startswith(prefix) or bytes(key) == local.key:
            raise ValueError
        name = payload[len(prefix):].decode("utf-8")
        if not name.isprintable() or not 1 <= len(name) <= 255:
            raise ValueError
        key.to_curve25519_public_key()  # Must support authenticated checks after restart.
        return Identity(bytes(key), name)

    def send(self, status: bytes) -> bytes:
        return bytes(self.box.encrypt(self.role + status))

    def expect(self, message: bytes, status: bytes):
        if self.box.decrypt(frame(message)) != self.other + status:
            raise ValueError


def check_box(key: SigningKey, peer_key: bytes) -> Box:
    return Box(key.to_curve25519_private_key(), VerifyKey(peer_key).to_curve25519_public_key())
