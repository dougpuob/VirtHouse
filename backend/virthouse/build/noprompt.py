"""Rebuild a Windows install ISO so UEFI boots Setup without "Press any key".

OVMF shows "Press any key to boot from CD or DVD..." for only a few seconds.
Packer's boot_command keystrokes race that window, and when they miss it the
firmware falls through to the UEFI shell and Setup never starts. Microsoft
ships efisys_noprompt.bin and cdboot_noprompt.efi on the same media; swapping
them in removes the prompt, so the CD boots Setup every time.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_BOOT = Path("efi/microsoft/boot")
_SWAPS = (
    (_BOOT / "efisys_noprompt.bin", _BOOT / "efisys.bin"),
    (_BOOT / "cdboot_noprompt.efi", _BOOT / "cdboot.efi"),
)


def noprompt_iso(iso_path: Path, checksum: str, cache_dir: Path) -> Path | None:
    """Return a cached no-prompt copy of this Windows ISO, building it once.

    Returns None when the media has no no-prompt boot files or the rebuild
    tools (7z, xorriso) are missing, so the caller can fall back to the
    original ISO and its boot_command.
    """
    digest = checksum.split(":", 1)[-1][:16] or "nocsum"
    target = cache_dir / f"{iso_path.stem}-noprompt-{digest}.iso"
    if target.is_file() and target.stat().st_size > 0:
        return target
    sevenzip = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    xorriso = shutil.which("xorriso")
    if not sevenzip or not xorriso:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="noprompt-", dir=cache_dir) as tmp:
        root = Path(tmp) / "iso"
        try:
            subprocess.run(
                [sevenzip, "x", "-y", f"-o{root}", str(iso_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1800,
            )
        except (subprocess.SubprocessError, OSError):
            return None
        swapped = False
        for source, dest in _SWAPS:
            if (root / source).is_file() and (root / dest).is_file():
                shutil.copyfile(root / source, root / dest)
                swapped = True
        if not swapped or not (root / "boot" / "etfsboot.com").is_file():
            return None
        partial = Path(tmp) / "out.iso"
        try:
            subprocess.run(
                [
                    xorriso, "-as", "mkisofs",
                    "-iso-level", "3",
                    "-volid", "VIRTHOUSE_WINSETUP",
                    "-eltorito-boot", "boot/etfsboot.com",
                    "-eltorito-catalog", "boot/boot.cat",
                    "-no-emul-boot", "-boot-load-size", "8", "-boot-info-table",
                    "-eltorito-alt-boot",
                    "-e", "efi/microsoft/boot/efisys.bin",
                    "-no-emul-boot",
                    "-isohybrid-gpt-basdat",
                    "-o", str(partial),
                    ".",
                ],
                cwd=root,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1800,
            )
        except (subprocess.SubprocessError, OSError):
            return None
        os.replace(partial, target)
    return target
