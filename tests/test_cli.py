import asyncio
import json
from types import SimpleNamespace

import pytest

from virthouse.vm import cli


async def test_local_cli_handshake(tmp_path, monkeypatch):
    path = tmp_path / 'private/cli.sock'
    monkeypatch.setenv('VIRTHOUSE_CLI_SOCKET', str(path))
    monkeypatch.setenv('VIRTHOUSE_UBUNTU_SSH_IMAGES', 'ubuntu.qcow2')
    vm = SimpleNamespace(id='one', pid=42, status='ready', ssh_port=22001, base_image='ubuntu.qcow2', managed_ssh=None)

    async def identity(record, user):
        assert record is vm and user == 'virthouse'
        return tmp_path / 'test-id'

    monkeypatch.setattr(cli, 'console_identity', identity)
    async with cli.cli_socket({'one': vm}):
        assert path.parent.stat().st_mode & 0o077 == 0
        reader, writer = await asyncio.open_unix_connection(path)
        writer.write(b'{"id":"one","pid":42}\n')
        await writer.drain()
        assert json.loads(await reader.readline()) == {
            'identity': str(tmp_path / 'test-id'), 'port': 22001, 'windows': False,
        }
        writer.close()
        await writer.wait_closed()
        with pytest.raises(RuntimeError):
            await cli.prepare({'one': vm}, {'id': 'one', 'pid': 123})
        vm.base_image = 'windows-q35-4.qcow2'
        vm.managed_ssh = 'windows'
        assert (await cli.prepare({'one': vm}, {'id': 'one', 'pid': 42}))['windows']
    assert not path.exists()


async def test_reject_shared_socket_directory(tmp_path, monkeypatch):
    shared = tmp_path / 'shared'
    shared.mkdir()
    shared.chmod(0o755)
    monkeypatch.setenv('VIRTHOUSE_CLI_SOCKET', str(shared / 'cli.sock'))
    with pytest.raises(RuntimeError, match='private'):
        async with cli.cli_socket({}):
            pytest.fail('shared socket directory allowed')
