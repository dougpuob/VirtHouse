"""Fixed, read-only guest probes. Never accept a command from the client."""
import asyncio
import base64
import time

from virthouse.vm.qmp import _execute, agent_lock


_LINUX_NETWORK = r'''
awk 'NR > 2 && $1 != "lo:" {rx += $2; tx += $10}
     END {printf "net %.0f %.0f\n", rx, tx}' /proc/net/dev
set -- /proc/net/tcp
if [ -r /proc/net/tcp6 ]; then set -- "$@" /proc/net/tcp6; fi
awk '$4 == "01" {split($3,a,":"); n++; if (!seen[a[1]]++) peers++}
     END {print "tcp", n+0, peers+0}' "$@"
'''
_LINUX_PROCESSES = 'exec ps -e -o pid=,state=,rss=,comm='
_WINDOWS_NETWORK = r'''
$rx = $tx = 0L
foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
    if ($nic.NetworkInterfaceType -ne 'Loopback') {
        $stats = $nic.GetIPStatistics()
        $rx += $stats.BytesReceived
        $tx += $stats.BytesSent
    }
}
"net $rx $tx"
$ip = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
$tcp = @($ip.GetActiveTcpConnections() | Where-Object State -eq 'Established')
$peers = @($tcp | ForEach-Object { $_.RemoteEndPoint.Address.ToString() } | Sort-Object -Unique)
"tcp $($tcp.Count) $($peers.Count)"
'''
_WINDOWS_PROCESSES = r'''
Get-Process | ForEach-Object {
    $state = if (!$_.Responding) { 'Unresponsive' } elseif ($_.MainWindowHandle) { 'Responding' } else { 'Active' }
    "$($_.Id) $state $([long]($_.WorkingSet64 / 1KB)) $($_.ProcessName)"
}
'''
_STATES = {'R': 'Running', 'S': 'Sleeping', 'D': 'Disk sleep', 'T': 'Stopped',
           't': 'Tracing', 'Z': 'Zombie', 'I': 'Idle', 'X': 'Dead'}


def _probe(kernel: str, network: bool, processes: bool) -> dict:
    if kernel.lower() == 'linux':
        script = 'set -e\nexport LC_ALL=C\n'
        if network:
            script += _LINUX_NETWORK
        if processes:
            script += _LINUX_PROCESSES
        return {'path': '/bin/sh', 'arg': ['-c', script], 'capture-output': True}
    if kernel.lower() == 'windows':
        script = "$ErrorActionPreference='Stop'\n[Console]::OutputEncoding=[Text.UTF8Encoding]::new()\n"
        if network:
            script += _WINDOWS_NETWORK
        if processes:
            script += _WINDOWS_PROCESSES
        return {
            'path': r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe',
            'arg': ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-EncodedCommand',
                    base64.b64encode(script.encode('utf-16le')).decode()],
            'capture-output': True,
        }
    raise RuntimeError('Unsupported guest')


def _parse(output: str, network: bool, processes: bool) -> dict:
    lines = iter(output.splitlines())
    data = {'sampled_at': time.monotonic()}
    if network:
        net, rx, tx = next(lines, '').split()
        tcp, connections, peers = next(lines, '').split()
        if net != 'net' or tcp != 'tcp':
            raise ValueError('Invalid guest counters')
        data.update(rx=int(rx), tx=int(tx), connections=int(connections), peers=int(peers))
    if processes:
        rows = []
        for line in lines:
            pid, state, rss, name = line.split(None, 3)
            rows.append(dict(pid=int(pid), state=_STATES.get(state, state), memory=int(rss)*1024, name=name))
        data['processes'] = rows
    return data


async def _guest_output(socket: str, make_probe) -> str:
    async with asyncio.timeout(8), agent_lock(socket):
        reader, writer = await asyncio.open_unix_connection(socket, limit=4 * 1024 * 1024)
        try:
            info = await _execute(reader, writer, 'guest-get-osinfo', 2)
            kernel = info.get('kernel-type') or ''
            if info.get('id') == 'mswindows' or info.get('name') == 'Microsoft Windows':
                kernel = 'windows'
            elif not kernel and (info.get('id') == 'ubuntu' or info.get('name') == 'Ubuntu'):
                kernel = 'linux'
            probe = make_probe(kernel.lower())
            job = await _execute(reader, writer, 'guest-exec', 2, probe)
            while True:
                await asyncio.sleep(.15)
                result = await _execute(reader, writer, 'guest-exec-status', 2, {'pid': job['pid']})
                if result['exited']:
                    break
            if result.get('exitcode') != 0 or result.get('out-truncated'):
                raise RuntimeError('Guest probe failed')
            return base64.b64decode(result['out-data']).decode('utf-8-sig', 'replace')
        finally:
            writer.close()
            await writer.wait_closed()


async def guest_snapshot(socket: str, network: bool, processes: bool) -> dict:
    output = await _guest_output(socket, lambda kernel: _probe(kernel, network, processes))
    return _parse(output, network, processes)
