"""FastAPI dependency helpers."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import Depends, Request
from starlette.requests import HTTPConnection

from virthouse.config.models import SystemConfig
from virthouse.vm.manager import VmManager


def trusted_console(connection: HTTPConnection) -> bool:
    scheme = {"ws": "http", "wss": "https"}.get(connection.url.scheme, connection.url.scheme)
    origin = connection.headers.get("origin")
    if origin is not None and origin != f"{scheme}://{connection.url.netloc}":
        return False
    if connection.url.hostname in ("localhost", "127.0.0.1", "::1"):
        return connection.client is not None and connection.client.host in ("127.0.0.1", "::1")
    # Serve replaces identity headers on its local upstream connection.
    login = os.getenv("VIRTHOUSE_TAILSCALE_LOGIN")
    server = connection.scope.get("server")
    return (
        bool(login) and server is not None and server[0] in ("127.0.0.1", "::1")
        and scheme == "https" and (connection.url.hostname or "").endswith(".ts.net")
        and connection.headers.getlist("tailscale-user-login") == [login]
    )


def get_config(request: Request) -> SystemConfig:
    """Return the SystemConfig attached at application startup."""
    return request.app.state.config


def get_vms(request: Request) -> VmManager:
    """Return the VM manager attached at application startup."""
    return request.app.state.vms


ConfigDep = Annotated[SystemConfig, Depends(get_config)]
