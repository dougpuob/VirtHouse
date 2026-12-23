"""Enroll per-boot SSH console identities on explicitly selected images."""
import asyncio
import base64
import os
from pathlib import Path
import re
import tempfile

from virthouse.config.images import ManagedSSH
from virthouse.vm.models import RuntimeRecord
from virthouse.vm.qmp import _execute, agent_lock


_keys = tempfile.TemporaryDirectory(prefix="virthouse-console-")
_lock = asyncio.Lock()

# Only public keys cross the guest-agent channel. Keep existing administrator
# keys available to the account without granting our key to other admins.
_SETUP = r"""
$ErrorActionPreference = 'Stop'
$null = Get-LocalUser -Name virthouse
$dir = "$env:ProgramData\ssh"
$hostKey = Get-Content "$dir\ssh_host_ed25519_key.pub" -Raw
$registry = 'HKLM:\SOFTWARE\OpenSSH'
$shell = (Get-ItemProperty $registry).DefaultShell
if ($shell -like '*\pwsh.exe') {
    $probe = Start-Process -FilePath $shell -ArgumentList '-NoProfile -NonInteractive -Command exit' -Wait -PassThru -WindowStyle Hidden
    if ($probe.ExitCode -ne 0) {
        Set-ItemProperty $registry DefaultShell (Join-Path $PSHOME powershell.exe)
    }
}
$file = "$dir\virthouse_console_keys"
Set-Content -LiteralPath $file -Value 'restrict,pty PUBLIC_KEY' -Encoding ascii
& icacls.exe $file /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Key ACL failed' }
$config = "$dir\sshd_config"
$original = [IO.File]::ReadAllText($config)
if (!$original.Contains('__PROGRAMDATA__/ssh/virthouse_console_keys')) {
    $group = [regex]'(?im)^Match\s+Group\s+administrators\s*$'
    if (!$group.IsMatch($original)) { throw 'Unexpected Windows SSH configuration' }
    $rule = "Match User virthouse`r`n    AuthorizedKeysFile __PROGRAMDATA__/ssh/virthouse_console_keys __PROGRAMDATA__/ssh/administrators_authorized_keys`r`n"
    $sshd = (Get-Process sshd | Select-Object -First 1).Path
    try {
        [IO.File]::WriteAllText($config, $group.Replace($original, $rule + '$0', 1))
        & $sshd -t -f $config
        if ($LASTEXITCODE -ne 0) { throw 'Invalid sshd configuration' }
        Restart-Service sshd
    } catch {
        [IO.File]::WriteAllText($config, $original)
        Start-Service sshd
        throw
    }
}
Write-Output $hostKey.Trim()
"""


async def _enroll(socket: str, public: str, *, ubuntu: bool) -> str:
    reader, writer = await asyncio.open_unix_connection(socket)
    try:
        if ubuntu:
            path = '/usr/bin/cat'
            args = ['/etc/ssh/ssh_host_ed25519_key.pub']
        else:
            path = r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
            script = _SETUP.replace('PUBLIC_KEY', public)
            args = ['-NoProfile', '-NonInteractive', '-EncodedCommand',
                    base64.b64encode(script.encode('utf-16le')).decode()]
        result = await _execute(reader, writer, 'guest-exec', 4, {
            'path': path, 'arg': args, 'capture-output': True,
        })
        while True:
            await asyncio.sleep(.25)
            status = await _execute(reader, writer, 'guest-exec-status', 4, {'pid': result['pid']})
            if status['exited']:
                break
        output = base64.b64decode(status.get('out-data', '')).decode('ascii', 'replace')
        host = re.search(r'^ssh-ed25519 [A-Za-z0-9+/]{68}(?=\s|$)', output, re.M)
        if status.get('exitcode') != 0 or not host:
            raise RuntimeError('Console host key unavailable')
        if ubuntu:
            await _execute(reader, writer, 'guest-ssh-add-authorized-keys', 4, {
                'username': 'virthouse', 'keys': [f'restrict,pty {public}'], 'reset': False,
            })
        return host.group()
    finally:
        writer.close()
        await writer.wait_closed()


def ssh_platform(vm: RuntimeRecord) -> ManagedSSH | None:
    """Use the booted image's policy, falling back to legacy host allowlists."""
    if not vm.base_image:
        return None
    if vm.managed_ssh:
        return vm.managed_ssh
    if vm.base_image in {name.strip() for name in os.getenv('VIRTHOUSE_UBUNTU_SSH_IMAGES', '').split(',')}:
        return 'ubuntu'
    images = {name.strip() for name in os.getenv('VIRTHOUSE_WINDOWS_SSH_IMAGES', '').split(',')}
    images.add(os.getenv('VIRTHOUSE_WINDOWS_SSH_IMAGE', ''))
    return 'windows' if vm.base_image in images else None


async def console_identity(vm: RuntimeRecord, user: str) -> Path | None:
    platform = ssh_platform(vm)
    if user != 'virthouse' or not platform:
        return None
    if not vm.qga_socket or not vm.pid:
        raise RuntimeError('Guest agent unavailable')
    key = Path(_keys.name) / f'{vm.id}-{vm.pid}'
    hosts = key.with_suffix('.hosts')
    async with _lock:
        if not hosts.exists():
            if not key.exists():
                proc = await asyncio.create_subprocess_exec(
                    'ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'virthouse', '-f', str(key),
                    stdin=asyncio.subprocess.DEVNULL,
                )
                if await proc.wait():
                    raise RuntimeError('Could not generate VM identity')
            public = key.with_suffix('.pub').read_text().strip()
            async with asyncio.timeout(30), agent_lock(vm.qga_socket):
                host = await _enroll(vm.qga_socket, public, ubuntu=platform == 'ubuntu')
            hosts.write_text(f'guest-{vm.id} {host}\n')
    return key
