"""Single administrator sessions and separately scoped CLI credentials."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocketException
from pydantic import BaseModel, SecretStr
from starlette.requests import HTTPConnection

from virthouse.api.deps import trusted_console

router = APIRouter(prefix="/api/v1/auth", tags=["access"])
COOKIE = "vh_session"
LIFETIME = 12 * 3600


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def password_hash(value: str, salt: bytes) -> bytes:
    return hashlib.scrypt(value.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=192 * 1024**2)


class Access:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600))
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.password_lock = threading.Lock()
        self.sessions: dict[bytes, float] = {}
        self.failures: deque[float] = deque()
        self.local_key = secrets.token_urlsafe(32)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS admin (
                id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, password BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tokens (
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                hash BLOB UNIQUE NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT
            );
            CREATE TABLE IF NOT EXISTS vm_list_grants (token_id TEXT PRIMARY KEY);
        """)

    def initial(self):
        with self.lock:
            return self.db.execute("SELECT 1 FROM admin").fetchone() is None

    def valid(self, conn: HTTPConnection):
        with self.lock:
            return self.sessions.get(digest(conn.cookies.get(COOKIE, "")), 0) > time.monotonic()

    def login(self, request: Request, username: str, password: str, change: str | None = None):
        # Serialize expensive password checks, keeping the event loop and token reads free.
        with self.password_lock:
            if change is not None and not self.valid(request):
                raise HTTPException(401, "Sign in again.")
            with self.lock:
                row = self.db.execute("SELECT * FROM admin").fetchone()
            if row is None and not trusted_console(request):
                raise HTTPException(403, "Complete initial setup on localhost or through the trusted console.")
            t = time.monotonic()
            while self.failures and self.failures[0] < t - 60:
                self.failures.popleft()
            if len(self.failures) >= 8:
                raise HTTPException(429, "Too many attempts. Try again in one minute.")
            verified = bool(password) and (
                secrets.compare_digest(password_hash(password, row["salt"]), row["password"])
                if row else secrets.compare_digest(password.encode(), b"admin")
            )
            if username != "admin" or not verified:
                self.failures.append(t)
                raise HTTPException(401, "Incorrect username or password.")
            self.failures.clear()
            if change is not None:
                if not change:
                    raise HTTPException(400, "Enter a password.")
                salt = secrets.token_bytes(16)
                hashed = password_hash(change, salt)
                with self.lock, self.db:
                    self.db.execute("INSERT OR REPLACE INTO admin VALUES (1, ?, ?)", (salt, hashed))
                    self.sessions.clear()
            secret = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions = {k: end for k, end in self.sessions.items() if end > t}
                self.sessions[digest(secret)] = t + LIFETIME
            return secret

    def issue(self, name: str):
        name = name.strip()
        if not 1 <= len(name) <= 64 or not name.isprintable():
            raise HTTPException(400, "Enter a name of 1 to 64 characters.")
        key = "vh_" + secrets.token_urlsafe(32)
        token_id = secrets.token_hex(8)
        try:
            with self.lock, self.db:
                self.db.execute("INSERT INTO tokens VALUES (?, ?, ?, ?, NULL)", (token_id, name, digest(key), now()))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "That token name is already in use.") from exc
        return {"id": token_id, "name": name, "token": key}

    def authenticate(self, key: str):
        with self.lock, self.db:
            row = self.db.execute("SELECT id FROM tokens WHERE hash=?", (digest(key),)).fetchone()
            if row is None:
                raise HTTPException(401, "Invalid or revoked API token.", headers={"WWW-Authenticate": "Bearer"})
            if not row["id"] or not row["id"].strip():
                raise HTTPException(500, "The API token record has an empty token ID. Contact the host administrator.")
            self.db.execute("UPDATE tokens SET last_used_at=? WHERE id=?", (now(), row["id"]))
            return row["id"]


def transport(conn: HTTPConnection):
    scheme = {"ws": "http", "wss": "https"}.get(conn.url.scheme, conn.url.scheme)
    origin = conn.headers.get("origin")
    if origin is not None and origin != f"{scheme}://{conn.url.netloc}":
        raise HTTPException(403, "Cross-origin request denied.")
    if scheme != "https" and not trusted_console(conn):
        raise HTTPException(403, "Use HTTPS or localhost.")


def require_session(conn: HTTPConnection):
    transport(conn)
    if not conn.app.state.access.valid(conn):
        raise HTTPException(401, "Sign in to VirtHouse.")


async def require_admin(conn: HTTPConnection):
    store = conn.app.state.access
    # The host CLI receives a process-local credential on the private Unix socket.
    local_path = conn.url.path
    if (conn.scope["type"] == "http" and conn.url.hostname == "127.0.0.1" and trusted_console(conn)
            and (local_path in ("/api/v1/vms", "/api/v1/images")
                 or (conn.scope["method"] == "DELETE" and local_path.startswith("/api/v1/vms/")))
            and secrets.compare_digest(conn.headers.get("x-vh-local", "").encode(), store.local_key.encode())):
        return
    try:
        require_session(conn)
        if store.initial():
            raise HTTPException(403, "Confirm the admin password first.")
    except HTTPException as exc:
        if conn.scope["type"] == "websocket":
            raise WebSocketException(1008) from exc
        raise


def bearer(request: Request) -> str:
    transport(request)
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not key.strip() or len(request.headers.getlist("authorization")) != 1:
        raise HTTPException(401, "API token required.", headers={"WWW-Authenticate": "Bearer"})
    return request.app.state.access.authenticate(key)


class Login(BaseModel):
    username: str
    password: SecretStr


class Password(BaseModel):
    current_password: SecretStr
    new_password: SecretStr


class TokenName(BaseModel):
    name: str


def session_response(request, response, key):
    response.set_cookie(COOKIE, key, httponly=True, secure=request.url.scheme == "https",
                        samesite="strict", max_age=LIFETIME, path="/api/v1")
    return status(request, response, authenticated=True)


def status(request, response, authenticated):
    response.headers["Cache-Control"] = "no-store"
    return {"username": "admin" if authenticated else None,
            "must_change": authenticated and request.app.state.access.initial()}


@router.get("/session")
def session(request: Request, response: Response):
    transport(request)
    return status(request, response, request.app.state.access.valid(request))


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    transport(request)
    key = request.app.state.access.login(request, body.username, body.password.get_secret_value())
    return session_response(request, response, key)


@router.post("/logout")
def logout(request: Request, response: Response):
    transport(request)
    store = request.app.state.access
    with store.lock:
        store.sessions.pop(digest(request.cookies.get(COOKIE, "")), None)
    response.delete_cookie(COOKIE, path="/api/v1")
    return status(request, response, False)


@router.put("/password", dependencies=[Depends(require_session)])
def password(body: Password, request: Request, response: Response):
    key = request.app.state.access.login(request, "admin", body.current_password.get_secret_value(),
                                         body.new_password.get_secret_value())
    audit(request, "admin.password", "Administrator changed password.")
    return session_response(request, response, key)


def audit(request, action, message):
    request.app.state.history.record(level="information", action=action, subject_kind="host",
                                     subject_name="VirtHouse", message=message)


def token_admin(request: Request):
    require_session(request)
    if request.app.state.access.initial():
        raise HTTPException(403, "Confirm the admin password first.")


@router.get("/tokens", dependencies=[Depends(token_admin)])
def tokens(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    store = request.app.state.access
    with store.lock:
        return [dict(row) for row in store.db.execute(
            "SELECT id,name,created_at,last_used_at, "
            "id IN (SELECT token_id FROM vm_list_grants) AS list_all_vms "
            "FROM tokens ORDER BY created_at DESC")]


class VmListGrant(BaseModel):
    enabled: bool


@router.put("/tokens/{token_id}/vm-list", dependencies=[Depends(token_admin)], status_code=204)
def set_vm_list_grant(token_id: str, body: VmListGrant, request: Request):
    store = request.app.state.access
    with store.lock, store.db:
        if not store.db.execute("SELECT 1 FROM tokens WHERE id=?", (token_id,)).fetchone():
            raise HTTPException(404, "Token no longer exists.")
        if body.enabled:
            store.db.execute("INSERT OR IGNORE INTO vm_list_grants VALUES (?)", (token_id,))
        else:
            store.db.execute("DELETE FROM vm_list_grants WHERE token_id=?", (token_id,))
    audit(request, "token.vm_list", f"Administrator {'enabled' if body.enabled else 'disabled'} host VM listing for token {token_id}.")


@router.post("/tokens", dependencies=[Depends(token_admin)], status_code=201)
def create_token(body: TokenName, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    result = request.app.state.access.issue(body.name)
    audit(request, "token.create", f"Administrator created API token {result['name']}.")
    return result


@router.delete("/tokens/{token_id}", dependencies=[Depends(token_admin)], status_code=204)
async def revoke(token_id: str, request: Request):
    store = request.app.state.access
    with store.lock, store.db:
        if not store.db.execute("DELETE FROM tokens WHERE id=?", (token_id,)).rowcount:
            raise HTTPException(404, "Token no longer exists.")
        store.db.execute("DELETE FROM vm_list_grants WHERE token_id=?", (token_id,))
    audit(request, "token.revoke", f"Administrator revoked API token {token_id}.")
    from virthouse.api.devices import cancel_runner
    await cancel_runner(request.app.state, token_id)
    await request.app.state.jobs.revoke(token_id)
