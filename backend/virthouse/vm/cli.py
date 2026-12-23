"""Local CLI handshake through a private service-account Unix socket."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import stat

from virthouse.vm.console_keys import console_identity, ubuntu_image
from virthouse.vm.errors import VmNotFound


async def prepare(manager, request: dict) -> dict:
    vm = manager.get(request['id'])
    pid, port = vm.pid, vm.ssh_port
    if not pid or not port or vm.status not in {'booting', 'ready'} or request['pid'] != pid:
        raise RuntimeError('VM unavailable or restarted')
    key = await console_identity(vm, 'virthouse')
    if not key:
        return {'error': 'Image not enabled for managed SSH', 'retry': False}
    if manager.get(vm.id) is not vm or (vm.pid, vm.ssh_port) != (pid, port):
        raise RuntimeError('VM changed during SSH setup')
    return {'identity': str(key), 'port': port, 'windows': not ubuntu_image(vm.base_image)}


@asynccontextmanager
async def cli_socket(manager, local_key=None):
    configured = os.getenv('VIRTHOUSE_CLI_SOCKET')
    if not configured:
        yield
        return
    path = Path(configured).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise RuntimeError('VIRTHOUSE_CLI_SOCKET requires a private 0700 directory')

    async def handle(reader, writer):
        try:
            try:
                line = await asyncio.wait_for(reader.readline(), 5)
                data = json.loads(line)
                if local_key and data == {"op": "local"}:
                    reply = {"key": local_key}
                else:
                    reply = await prepare(manager, data)
            except (KeyError, ValueError, TypeError, VmNotFound):
                reply = {'error': 'Invalid VM request', 'retry': False}
            except (OSError, RuntimeError, asyncio.IncompleteReadError):
                reply = {'error': 'Guest Agent not ready', 'retry': True}
            writer.write(json.dumps(reply).encode() + b'\n')
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_unix_server(handle, path, limit=1024):
        try:
            yield
        finally:
            path.unlink(missing_ok=True)
