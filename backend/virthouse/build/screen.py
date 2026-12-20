"""Template hooks and screenshot keeping for a Packer display."""

from __future__ import annotations

import hashlib
import re
import socket
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from virthouse.build.errors import BuildError

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SOURCE = 'source "qemu" "image" {\n'


@dataclass
class Storyboard:
    """Which frames of one pack are worth keeping."""

    last_hash: bytes | None = None
    last_kept_at: float = 0.0
    last_label: str = ""
    frame: int = 0
    kept: int = 0
    labels: list[str] = field(default_factory=list)


def safe_name(name: str) -> str:
    """Return the output-directory leaf Packer will use."""
    leaf = name.strip().replace("\\", "").replace("/", "")
    if not leaf or leaf in {".", ".."}:
        raise BuildError("The pack needs a name.")
    return leaf


def free_vnc_port() -> int:
    """Return a free TCP port in the range Packer gives QEMU for VNC."""
    for port in range(5900, 6000):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise BuildError("No VNC port is free for Packer.")


def hcl_string(value: str) -> str:
    """Quote one HCL string."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def instrument_hcl(
    hcl: str,
    qmp_socket: Path,
    vnc_port: int,
    extra_qemuargs: list[list[str]] | None = None,
) -> str:
    """Give Packer's QEMU a fixed shared VNC port and a QMP socket.

    Packer types the boot command on that VNC display. ``share=force-shared``
    keeps Packer's connection when a view-only client attaches. QMP screendump
    still keeps a screenshot when the picture changes.

    No ``bootindex`` is set. With OVMF, giving the virtio disk a bootindex makes
    the firmware skip the CD drives entirely and drop to the UEFI shell, and a
    ``-global ide-cd.bootindex`` fails when several CD drives share it. Left
    alone, OVMF tries the install CD first; Windows and Ubuntu both wait for a
    key press ("Press any key to boot from CD or DVD") that nobody sends after
    the install, so the reboot falls through to the installed disk.
    """
    if _SOURCE not in hcl:
        raise BuildError('The template has no qemu source.')
    display = vnc_port - 5900
    if display < 0 or display > 99:
        raise BuildError("The VNC port is outside the range Packer gives QEMU.")
    socket_arg = f"unix:{qmp_socket},server=on,wait=off"
    vnc_arg = f"127.0.0.1:{display},share=force-shared"
    extras = ""
    for args in extra_qemuargs or []:
        quoted = ", ".join(hcl_string(part) for part in args)
        extras += f"    [ {quoted} ],\n"
    extra = (
        '  vnc_bind_address  = "127.0.0.1"\n'
        f"  vnc_port_min      = {vnc_port}\n"
        f"  vnc_port_max      = {vnc_port}\n"
        "  qemuargs = [\n"
        f"    [ \"-vnc\", {hcl_string(vnc_arg)} ],\n"
        f"    [ \"-qmp\", {hcl_string(socket_arg)} ],\n"
        f"{extras}"
        "  ]\n"
    )
    return hcl.replace(_SOURCE, _SOURCE + extra, 1)


def step_label(line: str) -> str:
    """Return the Packer step text, without the UI prefix."""
    text = _ANSI.sub("", line).strip()
    text = re.sub(r"^(==>|-->)\s*", "", text)
    text = re.sub(r"^qemu(?:\.image)?:\s*", "", text)
    return text.strip()


def consider_frame(
    board: Storyboard,
    payload: bytes,
    label: str,
    now: float,
    *,
    keep_every: float,
    max_shots: int,
) -> bool:
    """Remember this frame on the storyboard when the picture changed.

    The first changed frame is always kept. Later frames are kept when the
    step label changed, or when ``keep_every`` seconds have passed. Identical
    frames are not kept. ``board.frame`` still advances so the live picture
    can refresh.
    """
    digest = hashlib.sha256(payload).digest()
    board.frame += 1
    changed = digest != board.last_hash
    board.last_hash = digest
    if not changed or board.kept >= max_shots:
        return False
    if board.kept and label == board.last_label and now - board.last_kept_at < keep_every:
        return False
    board.kept += 1
    board.last_kept_at = now
    board.last_label = label
    board.labels.append(label)
    return True


def ppm_to_png(data: bytes) -> bytes:
    """Encode an 8-bit binary PPM (QEMU screendump) as a PNG."""
    if not data.startswith(b"P6"):
        raise ValueError("screendump was not a PPM")
    rest = data.split(b"\n", 1)[1]
    dims, rest = rest.split(b"\n", 1)
    maxval, pixels = rest.split(b"\n", 1)
    width, height = (int(part) for part in dims.split())
    if maxval != b"255":
        raise ValueError("screendump PPM is not 8-bit")
    expected = width * height * 3
    if len(pixels) < expected:
        raise ValueError("screendump PPM is short")
    pixels = pixels[:expected]
    raw = b"".join(b"\x00" + pixels[row * width * 3:(row + 1) * width * 3] for row in range(height))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        body = tag + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
