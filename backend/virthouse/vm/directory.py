"""Read-only metadata for fixed VM locations, never a caller-supplied path."""
import base64
from pathlib import Path
import stat

from pydantic import BaseModel

from virthouse.vm.models import RuntimeRecord
from virthouse.vm.monitor import _guest_output


class Entry(BaseModel):
    name: str
    kind: str
    size: int | None
    modified: float


class Directory(BaseModel):
    path: str
    entries: list[Entry]


def runtime_directory(vm: RuntimeRecord) -> Directory:
    paths = [Path(p) for p in (vm.overlay, vm.qmp_socket, vm.qga_socket) if p]
    if vm.qmp_socket:
        paths.append(Path(vm.qmp_socket).with_suffix('.log'))
    entries = []
    for path in paths:
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        regular = stat.S_ISREG(info.st_mode)
        if regular or stat.S_ISSOCK(info.st_mode):
            entries.append(Entry(name=str(path), kind='File' if regular else 'Socket',
                                 size=info.st_size if regular else None, modified=info.st_mtime))
    return Directory(path='VM runtime files', entries=entries)


_LINUX = '''
import json, os, stat
root = '/home/virthouse'
if os.path.islink(root):
    raise ValueError('Unexpected home link')
rows = []
with os.scandir(root) as files:
    for f in files:
        try:
            s = f.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        kind = {'d':'Folder', '-':'File', 'l':'Link'}.get(stat.filemode(s.st_mode)[0], 'Other')
        rows.append(dict(name=f.name, kind=kind, size=s.st_size if kind=='File' else None, modified=s.st_mtime))
print(json.dumps(dict(path=root, entries=rows)))
'''

_WINDOWS = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$root = 'C:\Users\virthouse'
if ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected profile link' }
$rows = @(Get-ChildItem -LiteralPath $root -Force | ForEach-Object {
    $kind = if ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) { 'Link' } elseif ($_.PSIsContainer) { 'Folder' } else { 'File' }
    $size = if ($kind -eq 'File') { $_.Length } else { $null }
    @{name=$_.Name; kind=$kind; size=$size; modified=([DateTimeOffset]$_.LastWriteTimeUtc).ToUnixTimeSeconds()}
})
@{path=$root; entries=$rows} | ConvertTo-Json -Compress -Depth 4
'''


def _directory_probe(kernel: str) -> dict:
    if kernel == 'linux':
        return {'path': '/usr/bin/python3', 'arg': ['-I', '-c', _LINUX], 'capture-output': True}
    if kernel == 'windows':
        return {'path': r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe',
                'arg': ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-EncodedCommand',
                        base64.b64encode(_WINDOWS.encode('utf-16le')).decode()], 'capture-output': True}
    raise RuntimeError('Unsupported guest')


async def guest_directory(socket: str) -> Directory:
    return Directory.model_validate_json(await _guest_output(socket, _directory_probe))
