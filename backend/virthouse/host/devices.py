"""Linux inventory and exclusive, target-local device leases.

The server runs one event loop. Lease transitions never await. SQLite retains
occupied markers after an unclean exit so an orphan cannot be reassigned.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import re
import secrets
import time

from fastapi import HTTPException

from virthouse.host import vfio

TTL = 60
MAX_TTL = 86400


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    model: str
    driver: str
    group: str
    blocked: str
    args: tuple[str, ...] = field(repr=False)
    serial: str = field(default="", repr=False)
    can_prepare_vfio: bool = False

    @property
    def fingerprint(self):
        return hashlib.sha256(f"{self.id}/{self.model}/{self.serial}".encode()).hexdigest()


def read(path: Path):
    return path.read_text(errors="replace").strip()


def writable(path: Path):
    return os.access(path, os.R_OK | os.W_OK)


def inventory(root=Path("/sys/bus"), dev=Path("/dev")) -> dict[str, Device]:
    result = {}
    for path in sorted((root / "pci/devices").glob("*")):
        if not re.fullmatch(vfio.BDF, path.name):
            continue
        try:
            vendor, product = (read(path / f).removeprefix("0x") for f in ("vendor", "device"))
            model = f"{vendor}:{product}"
            kind = read(path / "class")[2:4]
            if kind == "06":  # PCI bridges
                continue
            name = {"20f8:2029": "HTX301"}.get(model) or {
                "01": "Storage controller", "02": "Network controller", "03": "Display controller",
                "04": "Multimedia controller", "0c": "Serial bus controller", "12": "Accelerator",
            }.get(kind, "PCIe device")
            driver = (path / "driver").resolve().name if (path / "driver").exists() else ""
            group = (path / "iommu_group").resolve() if (path / "iommu_group").exists() else None
            reason = ""
            if not group or not group.name.isdigit():
                reason = "Missing IOMMU group"
            elif {p.name for p in (group / "devices").iterdir()} != {path.name}:
                reason = "Shared IOMMU group"
            elif (path / "boot_vga").exists() and read(path / "boot_vga") == "1":
                reason = "Host boot display"
            elif driver != "vfio-pci":
                reason = "Requires vfio-pci"
            elif not all(writable(dev / "vfio" / node) for node in ("vfio", group.name)):
                reason = "No VFIO access"
            can_prepare = (kind == "12" and driver in ("", "vfio-pci")
                           and reason in ("Requires vfio-pci", "No VFIO access")
                           and not (path / "boot_vga").exists())
            result[path.name] = Device(path.name, name, model, driver, group.name if group else "",
                                       reason, ("-device", "vfio-pci,host=" + path.name),
                                       can_prepare_vfio=can_prepare)
        except (ValueError, OSError):
            continue
    for path in sorted((root / "usb/devices").glob("*")):
        if not re.fullmatch(r"\d+-[\d.]+", path.name):
            continue
        try:
            ident = "usb:" + path.name
            model = read(path / "idVendor") + ":" + read(path / "idProduct")
            name = read(path / "product") if (path / "product").exists() else "USB device"
            serial = read(path / "serial") if (path / "serial").exists() else ""
            interfaces = list(path.glob(path.name + ":*"))
            classes = {read(p / "bInterfaceClass") for p in interfaces} | {read(path / "bDeviceClass")}
            drivers = {(p / "driver").resolve().name for p in interfaces if (p / "driver").exists()}
            bus, addr = (int(read(path / f)) for f in ("busnum", "devnum"))
            node = dev / "bus/usb" / f"{bus:03d}" / f"{addr:03d}"
            reason = ""
            if not interfaces or classes & {"03", "08", "09"}:
                reason = "Protected input, storage, hub or unknown interface"
            elif drivers:
                reason = "Host driver attached"
            elif not serial:
                reason = "Missing USB serial number"
            elif not writable(node):
                reason = "No USB device access"
            result[ident] = Device(ident, name, model, ", ".join(sorted(drivers)), "", reason,
                                   ("-device", "qemu-xhci,id=ciusb", "-device",
                                    f"usb-host,bus=ciusb.0,hostdevice={node}"), serial)
        except (ValueError, OSError):
            continue
    return result


@dataclass
class Lease:
    device: Device
    owner: str
    label: str
    handle: str
    since: float
    ttl: int
    timer: asyncio.TimerHandle
    vm: str = ""


class Devices:
    def __init__(self, access, history):
        self.access, self.history = access, history
        self.leases: dict[str, Lease] = {}
        self.preparing: set[str] = set()
        self.scan = inventory
        with access.lock, access.db:
            access.db.executescript("""
                CREATE TABLE IF NOT EXISTS device_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1), lease_seconds INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS device_policy (device TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS device_busy (device TEXT PRIMARY KEY, vm TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS device_grants (actor TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS device_routes (peer TEXT PRIMARY KEY, address TEXT NOT NULL);
            """)

    def rows(self, sql, *args):
        with self.access.lock:
            return self.access.db.execute(sql, args).fetchall()

    def write(self, sql, *args):
        with self.access.lock, self.access.db:
            self.access.db.execute(sql, args)

    def audit(self, action, message):
        self.history.record(level="information", action="device." + action, subject_kind="host",
                            subject_name="VirtHouse", message=message)

    @property
    def lease_seconds(self):
        rows = self.rows("SELECT lease_seconds FROM device_settings WHERE id=1")
        return rows[0]["lease_seconds"] if rows else TTL

    def set_lease_seconds(self, seconds: int):
        previous = self.lease_seconds
        if previous != seconds:
            self.write("INSERT OR REPLACE INTO device_settings (id, lease_seconds) VALUES (1, ?)", seconds)
            self.audit("settings", f"Changed new device reservations from {previous} to {seconds} seconds.")

    def granted(self, actor):
        return bool(self.rows("SELECT 1 FROM device_grants WHERE actor=?", actor))

    def grant(self, actor, enabled):
        if enabled:
            self.write("INSERT OR IGNORE INTO device_grants VALUES (?)", actor)
        else:
            self.write("DELETE FROM device_grants WHERE actor=?", actor)
            self.cancel_owner(actor)
        self.audit("grant", f"{'Allowed' if enabled else 'Disabled'} device access for {actor}.")

    def require_idle(self, ident):
        if ident in self.preparing or ident in self.leases or self.rows("SELECT 1 FROM device_busy WHERE device=?", ident):
            raise HTTPException(409, "Device is in use.")

    async def prepare_vfio(self, ident, fingerprint, group):
        self.require_idle(ident)
        self.preparing.add(ident)
        try:
            device = (await asyncio.to_thread(self.scan)).get(ident)
            if (not device or not device.can_prepare_vfio or device.fingerprint != fingerprint
                    or device.group != group or self.rows("SELECT 1 FROM device_policy WHERE device=?", ident)):
                raise HTTPException(409, "Device changed or is ineligible for VFIO setup. Refresh Devices.")
            try:
                await asyncio.to_thread(vfio.invoke, device)
            except vfio.HostApproval:
                self.audit("vfio", f"Requested local approval for VFIO setup on {ident}.")
                return {"command": vfio.approval_command(device)}
            except vfio.SetupError as exc:
                self.audit("vfio", f"VFIO setup failed for {ident}: {exc}")
                raise HTTPException(503, str(exc)) from exc
            updated = (await asyncio.to_thread(self.scan)).get(ident)
            if not updated or updated.fingerprint != fingerprint or updated.group != group:
                raise HTTPException(409, "Hardware changed during VFIO setup. Refresh Devices.")
            if updated.blocked or updated.driver != "vfio-pci":
                raise HTTPException(409, updated.blocked or "VFIO binding failed.")
            self.audit("vfio", f"Prepared {ident} for VFIO passthrough.")
            return {"ready": True}
        finally:
            self.preparing.discard(ident)

    def configure(self, ident, fingerprint, enabled):
        self.require_idle(ident)
        if enabled:
            device = self.scan().get(ident)
            if not device or device.fingerprint != fingerprint or device.blocked:
                raise HTTPException(409, "Hardware changed or is unavailable.")
            self.write("INSERT OR REPLACE INTO device_policy VALUES (?,?)", ident, fingerprint)
        else:
            self.write("DELETE FROM device_policy WHERE device=?", ident)
        self.audit("policy", f"{'Enabled' if enabled else 'Disabled'} {ident} for device runners.")

    def snapshot(self, hardware, admin=False):
        self.expire()
        current_ttl = self.lease_seconds
        allowed = dict(self.rows("SELECT * FROM device_policy"))
        busy = dict(self.rows("SELECT * FROM device_busy"))
        devices = []
        for ident in sorted(hardware.keys() | allowed.keys() | busy.keys()):
            d = hardware.get(ident)
            lease = self.leases.get(ident)
            enabled = bool(d and allowed.get(ident) == d.fingerprint)
            if not admin and ident not in allowed:
                continue
            reason = d.blocked if d else "Device missing"
            if d and ident in allowed and not enabled:
                reason = "Hardware identity changed"
            state = "blocked" if reason else "available" if enabled else "disabled"
            remaining = elapsed = None
            if lease:
                elapsed = max(0, time.monotonic() - lease.since)
                state = "occupied" if lease.vm else "locked"
                if not lease.vm:
                    remaining = max(0, lease.ttl - elapsed)
            elif ident in busy:
                state, reason = "blocked", "Unconfirmed VM exit. Verify the old QEMU process before clearing."
            row = dict(id=ident, kind="USB" if ident.startswith("usb:") else "PCIe",
                       name=d.name if d else ident, model=d.model if d else "", state=state,
                       ttl=lease.ttl if lease else current_ttl, remaining=remaining, elapsed=elapsed, reason=reason)
            if admin:
                row.update(driver=d.driver if d else "", group=d.group if d else "",
                           can_prepare_vfio=bool(d and d.can_prepare_vfio and not lease and ident not in busy
                                                 and ident not in self.preparing and ident not in allowed),
                           fingerprint=d.fingerprint if d else "", enabled=enabled,
                           configured=ident in allowed, owner=lease.label if lease else "",
                           vm=busy.get(ident, ""), orphan=ident in busy and not lease)
            devices.append(row)
        return devices

    def expire(self):
        for ident, lease in list(self.leases.items()):
            if not lease.vm and time.monotonic() >= lease.since + lease.ttl:
                self.drop(ident, "expired")

    def timeout(self, ident, handle):
        lease = self.leases.get(ident)
        if lease and lease.handle == handle and not lease.vm:
            remaining = lease.since + lease.ttl - time.monotonic()
            if remaining <= 0:
                self.drop(ident, "expired")
            else:  # Some event loops schedule timers slightly early.
                lease.timer = asyncio.get_running_loop().call_later(remaining, self.timeout, ident, handle)

    def reserve(self, ident, owner, label):
        d = self.scan().get(ident)
        self.expire()
        if not d or d.blocked or not self.rows(
                "SELECT 1 FROM device_policy WHERE device=? AND fingerprint=?", ident, d.fingerprint):
            raise HTTPException(409, "Device is unavailable or disabled.")
        self.require_idle(ident)
        handle = secrets.token_hex(16)
        ttl = self.lease_seconds
        started = time.monotonic()
        timer = asyncio.get_running_loop().call_later(ttl, self.timeout, ident, handle)
        self.leases[ident] = Lease(d, owner, label, handle, started, ttl, timer)
        self.audit("lock", f"{label} reserved {ident} for {ttl} seconds.")
        return {"handle": handle, "ttl": ttl}

    def lookup(self, owner, handle):
        self.expire()
        for lease in self.leases.values():
            if lease.owner == owner and lease.handle == handle and not lease.vm:
                return lease
        raise HTTPException(409, "Reservation expired, already used or owned by another runner.")

    def claim(self, owner, handle, vm):
        lease = self.lookup(owner, handle)
        ident = lease.device.id
        if self.scan().get(ident) != lease.device:
            self.drop(ident, "changed")
            raise HTTPException(409, "Device changed before launch.")
        self.lookup(owner, handle)
        self.write("INSERT INTO device_busy VALUES (?,?)", ident, vm)
        lease.timer.cancel()
        lease.vm = vm
        lease.since = time.monotonic()
        self.audit("claim", f"{lease.label} assigned {ident} to RVM {vm}.")
        return lease.device

    def release_vm(self, vm):
        for ident, lease in list(self.leases.items()):
            if lease.vm == vm:
                self.write("DELETE FROM device_busy WHERE device=? AND vm=?", ident, vm)
                self.drop(ident, "released")

    def drop(self, ident, reason):
        lease = self.leases.pop(ident)
        lease.timer.cancel()
        self.audit(reason, f"{ident} {reason} ({lease.label}, {lease.vm or 'reservation'}).")

    def cancel_owner(self, actor):
        for ident, lease in list(self.leases.items()):
            if not lease.vm and (lease.owner == actor or lease.owner.startswith(actor + "/")):
                self.drop(ident, "cancelled")

    def close(self):
        for lease in self.leases.values():
            lease.timer.cancel()
