"""Interactive OpenSSH client for a VM's loopback port forward."""
import asyncio
import errno
import os
import re
import tempfile
import termios

from fastapi import WebSocket, WebSocketDisconnect

from virthouse.vm.models import RuntimeRecord
from virthouse.vm.console_keys import console_identity


_host_keys = tempfile.TemporaryDirectory(prefix="virthouse-ssh-")


async def _ready(fd: int, *, writing: bool = False) -> None:
    loop = asyncio.get_running_loop()
    event = asyncio.Event()
    register = loop.add_writer if writing else loop.add_reader
    unregister = loop.remove_writer if writing else loop.remove_reader
    register(fd, event.set)
    try:
        await event.wait()
    finally:
        unregister(fd)


async def _output(ws: WebSocket, fd: int) -> None:
    while True:
        await _ready(fd)
        try:
            data = os.read(fd, 32768)
        except BlockingIOError:
            continue
        except OSError as exc:
            if exc.errno == errno.EIO:  # Linux PTY slave closed
                return
            raise
        if not data:
            return
        await ws.send_bytes(data)


async def _input(ws: WebSocket, fd: int) -> None:
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect()
        if message.get("text") is not None:
            size = re.fullmatch(r"([0-9]{1,4})x([0-9]{1,4})", message["text"])
            if not size:
                return
            cols, rows = map(int, size.groups())
            termios.tcsetwinsize(fd, (max(1, min(rows, 500)), max(2, min(cols, 1000))))
            continue
        data = memoryview(message["bytes"])
        while data:
            try:
                data = data[os.write(fd, data):]
            except BlockingIOError:
                await _ready(fd, writing=True)


async def guest_terminal(ws: WebSocket, vm: RuntimeRecord) -> None:
    user = ws.query_params.get("user", "virthouse")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", user):
        await ws.close(code=1008)
        return
    await ws.accept()
    pid, port = vm.pid, vm.ssh_port
    try:
        key = await console_identity(vm, user)
    except (RuntimeError, OSError, ValueError, KeyError):
        await ws.close(code=1011, reason="SSH key setup unavailable. Wait for Guest Agent and SSH, then reconnect.")
        return
    if vm.pid != pid or vm.ssh_port != port or vm.status not in {"booting", "ready"}:
        await ws.close(code=1008, reason="VM changed. Reconnect to the running VM.")
        return
    if key:
        auth = ["-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={key}.hosts"]
    else:
        auth = ["-o", "PubkeyAuthentication=no", "-o", "StrictHostKeyChecking=ask",
                "-o", f"UserKnownHostsFile={_host_keys.name}/known_hosts"]
    master, slave = os.openpty()
    proc = None
    tasks = []
    try:
        os.set_blocking(master, False)
        termios.tcsetwinsize(slave, (24, 80))
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        # setsid gives ssh a controlling tty for its own login prompts. Never
        # load host credentials, ssh_config, forwarding or local escape commands.
        proc = await asyncio.create_subprocess_exec(
            "setsid", "--ctty", "ssh", "-F", "/dev/null", "-tt", "-e", "none",
            *auth, "-o", "IdentityAgent=none",
            "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=10",
            "-o", f"HostKeyAlias=guest-{vm.id}",
            "-p", str(port), "-l", user, "127.0.0.1",
            env={"PATH": "/usr/bin:/bin", "TERM": "xterm-256color", "LANG": "C.UTF-8"},
            stdin=slave, stdout=slave, stderr=slave,
        )
        os.close(slave)
        slave = -1
        tasks = [asyncio.create_task(_input(ws, master)), asyncio.create_task(_output(ws, master))]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        await ws.close()
    except WebSocketDisconnect:
        pass
    except OSError:
        await ws.close(code=1011, reason="SSH client unavailable")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if slave != -1:
            os.close(slave)
        os.close(master)
        if proc is not None:
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), 1)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
