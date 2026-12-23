"""Serve an opted-in Xorg desktop over a private socket per noVNC client."""

import asyncio
import os
from pathlib import Path
import socket
import subprocess

from fastapi import WebSocket

from virthouse.vm.vnc import bridge_vnc

INSTALL = Path.home() / ".local/opt/virthouse-x11vnc"
PASSWORD = Path.home() / ".config/virthouse/host-vnc.pass"


def session() -> dict[str, str] | None:
    if not PASSWORD.is_file():
        return None
    # The user service can outlive a graphical login. Get the current display.
    result = subprocess.run(
        ["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=3
    )
    env = dict(line.split("=", 1) for line in result.stdout.splitlines()
               if line.startswith(("XDG_SESSION_TYPE=", "DISPLAY=", "XAUTHORITY=")))
    return env if env.get("XDG_SESSION_TYPE") == "x11" else None


async def connect(ws: WebSocket, env: dict[str, str]) -> None:
    if ws.url.scheme != "wss" and (not ws.client or ws.client.host not in {"127.0.0.1", "::1"}):
        await ws.close(code=1008)
        return
    if (not env.get("DISPLAY") or not env.get("XAUTHORITY") or not PASSWORD.is_file()
            or PASSWORD.stat().st_mode & 0o077 or not PASSWORD.read_bytes().strip()
            or not (INSTALL / "usr/bin/x11vnc").is_file()):
        await ws.close(code=1011)
        return
    await ws.accept()
    parent, child = socket.socketpair()
    with parent, child:
        proc = await asyncio.create_subprocess_exec(
            str(INSTALL / "usr/bin/x11vnc"), "-inetd", "-norc", "-noremote", "-nosel",
            "-passwdfile", str(PASSWORD), "-display", env["DISPLAY"], "-auth", env["XAUTHORITY"],
            stdin=child, stdout=child, stderr=subprocess.DEVNULL,
            env={**os.environ, **env, "LD_LIBRARY_PATH": str(INSTALL / "usr/lib/x86_64-linux-gnu")},
        )
        child.close()
        try:
            reader, writer = await asyncio.open_connection(sock=parent)
            await bridge_vnc(ws, reader, writer, "Xorg", 0)
        finally:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
