"""Read a PNG of the display Packer's QEMU is drawing."""

from __future__ import annotations

import json
from pathlib import Path

from virthouse.build.screen import ppm_to_png
from virthouse.vm.qmp import execute

_PNG = b"\x89PNG\r\n\x1a\n"


async def capture_display(socket_path: Path, dest: Path) -> None:
    """Write a PNG of the QEMU display to ``dest``.

    ``screendump`` uses QMP, so Packer keeps the VNC connection it uses to
    type the boot command.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        await execute(
            socket_path,
            json.dumps({
                "execute": "screendump",
                "arguments": {"filename": str(dest), "format": "png"},
            }),
            timeout=15,
        )
    except (OSError, TimeoutError, ConnectionError, RuntimeError, json.JSONDecodeError):
        dest.unlink(missing_ok=True)
    data = dest.read_bytes() if dest.is_file() else b""
    if data.startswith(_PNG):
        return
    if data.startswith(b"P6"):
        dest.write_bytes(ppm_to_png(data))
        return
    ppm = dest.with_suffix(".ppm")
    await execute(
        socket_path,
        json.dumps({"execute": "screendump", "arguments": {"filename": str(ppm)}}),
        timeout=15,
    )
    dest.write_bytes(ppm_to_png(ppm.read_bytes()))
    ppm.unlink(missing_ok=True)
