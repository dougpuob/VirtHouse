import asyncio
import base64
import json

import pytest

from virthouse.vm.monitor import _parse, _probe, guest_snapshot


@pytest.mark.parametrize('info, executable', [
    ({'kernel-type': 'linux'}, '/bin/sh'),
    ({'id': 'ubuntu', 'name': 'Ubuntu', 'version-id': '24.04'}, '/bin/sh'),
    ({'id': 'mswindows', 'name': 'Microsoft Windows', 'kernel-version': '10.0'}, 'powershell.exe'),
])
async def test_combined_snapshot(tmp_path, info, executable):
    path = tmp_path / 'guest.sock'
    output = b'net 9876543210 456\ntcp 5 2\n  42 S 1024 worker thread\n'
    requests = []

    async def respond(reader, writer):
        try:
            for reply in [info, {'pid': 99}, {'exited': False},
                          {'exited': True, 'exitcode': 0, 'out-data': base64.b64encode(output).decode()}]:
                requests.append(json.loads(await reader.readline()))
                writer.write(json.dumps({'return': reply}).encode() + b'\n')
                await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_unix_server(respond, path=path):
        data = await guest_snapshot(str(path), True, True)
    assert requests[1]['arguments']['path'].endswith(executable)
    assert requests[-1] == {'execute': 'guest-exec-status', 'arguments': {'pid': 99}}
    assert (data['rx'], data['tx'], data['connections'], data['peers']) == (9876543210, 456, 5, 2)
    assert data['processes'] == [{'pid': 42, 'name': 'worker thread', 'state': 'Sleeping', 'memory': 1048576}]


def test_probe_scope_and_invalid_data():
    assert 'ps -e' not in _probe('Linux', True, False)['arg'][-1]
    win = _probe('windows', False, True)
    script = base64.b64decode(win['arg'][-1]).decode('utf-16le')
    assert 'Get-Process' in script and 'GetActiveTcpConnections' not in script
    assert _parse('0 Active 12 System Idle Process\r\n', False, True)['processes'][0]['pid'] == 0
    with pytest.raises(ValueError):
        _parse('net 0 0\n', True, False)
