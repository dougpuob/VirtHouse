#!/usr/bin/python3 -I
"""Also installed as a standalone, root-owned helper. Use only the standard library."""
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import time


HELPER = "/usr/local/sbin/virthouse-vfio"
BDF = r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]"
MODEL = r"[0-9a-f]{4}:[0-9a-f]{4}"


class SetupError(Exception):
    pass


class HostApproval(SetupError):
    pass


def approval_command(device):
    return shlex.join(["/usr/bin/sudo", "/usr/bin/python3", "-I", str(Path(__file__).resolve()),
                       device.id, device.model, device.group])


def check_device(pci, ident, model, group):
    path = pci / "devices" / ident
    actual = ":".join((path / key).read_text().strip().removeprefix("0x") for key in ("vendor", "device"))
    iommu = (path / "iommu_group").resolve(strict=True)
    if (actual != model or iommu.name != group
            or {p.name for p in (iommu / "devices").iterdir()} != {ident}):
        raise SetupError("Device or IOMMU group changed. Refresh Devices.")
    if not (path / "class").read_text().startswith("0x12") or (path / "boot_vga").exists():
        raise SetupError("Only isolated PCI accelerators are supported.")
    driver = path / "driver"
    if driver.is_symlink() and driver.resolve(strict=True) != pci / "drivers/vfio-pci":
        raise SetupError("A host driver is attached. No driver was detached.")
    return path


def prepare(ident, model, group, uid, pci=Path("/sys/bus/pci"), dev=Path("/dev/vfio")):
    if not (re.fullmatch(BDF, ident) and re.fullmatch(MODEL, model)
            and re.fullmatch(r"[0-9]+", group) and re.fullmatch(r"[0-9]+", uid)):
        raise SetupError("Invalid PCI device, group or service account.")
    path = check_device(pci, ident, model, group)
    if not Path("/usr/bin/setfacl").exists():
        raise SetupError("Install the acl package on the host and retry.")
    if not (path / "driver").is_symlink():
        if subprocess.run(["/usr/sbin/modprobe", "vfio-pci"], stderr=subprocess.DEVNULL).returncode:
            raise SetupError("Cannot load vfio-pci. Check the running kernel's modules and host logs.")
        check_device(pci, ident, model, group)
        if not (path / "driver").is_symlink():
            override = path / "driver_override"
            previous = override.read_text().strip()
            if previous not in ("", "(null)", "vfio-pci"):
                raise SetupError("Another PCI driver override is configured.")
            override.write_text("vfio-pci\n")
            try:
                (pci / "drivers/vfio-pci/bind").write_text(ident + "\n")
            finally:
                override.write_text("vfio-pci\n" if previous == "vfio-pci" else "\n")
    node = dev / group
    for _ in range(40):
        if node.exists():
            break
        time.sleep(.05)
    check_device(pci, ident, model, group)
    if not (path / "driver").is_symlink() or not node.exists() or not stat.S_ISCHR(node.lstat().st_mode):
        raise SetupError("VFIO group device did not appear. Check the kernel log.")
    if subprocess.run(["/usr/bin/setfacl", "-m", f"u:{uid}:rw", str(node)], stderr=subprocess.DEVNULL).returncode:
        raise SetupError("Cannot grant the service account access to its VFIO group.")


def invoke(device):
    """The service never invokes a writable copy of this module with sudo."""
    command = ["/usr/bin/sudo", "-n", "--", HELPER, device.id, device.model, device.group]
    try:
        info = Path(HELPER).lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise HostApproval("Host approval required.")
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=20, env={"PATH": "/usr/sbin:/usr/bin"})
    except subprocess.TimeoutExpired:
        raise SetupError("VFIO setup timed out. Refresh Devices before retrying.") from None
    except OSError:
        raise HostApproval("Host approval required.") from None
    if result.returncode:
        if result.stderr.startswith("virthouse-vfio: "):
            raise SetupError(result.stderr.removeprefix("virthouse-vfio: ").strip())
        raise HostApproval("Host approval required.")


if __name__ == "__main__":
    if len(sys.argv) != 4 or os.geteuid() != 0 or not os.environ.get("SUDO_UID"):
        sys.exit("Run this helper via sudo from the VirtHouse service account.")
    try:
        prepare(*sys.argv[1:], os.environ["SUDO_UID"])
        print("VFIO prepared. Check the device in VirtHouse and enable runner access when ready.")
    except (OSError, SetupError) as exc:
        sys.exit(f"virthouse-vfio: {exc}")
