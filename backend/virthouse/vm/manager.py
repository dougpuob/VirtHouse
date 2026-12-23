"""Start, stop, reset, and watch QEMU VMs in this backend process."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import subprocess
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from virthouse.config.models import SystemConfig
from virthouse.config.images import ImageCatalog
from virthouse.config.packer_templates import list_templates
from virthouse.history.store import HistoryStore
from virthouse.vm import overlay as overlay_mod
from virthouse.vm import process as process_mod
from virthouse.vm import qmp as qmp_mod
from virthouse.vm.errors import VmError, VmNotFound
from virthouse.vm.models import QmpCommandResult, QmpView, RuntimeRecord, VmSpec, VmStatusView
from virthouse.vm.network import assign_subnet, next_ordinal
from virthouse.vm.resources import HostResources, ensure_capacity, read_host_resources, read_host_view

logger = logging.getLogger(__name__)

# Packer reserves 5900–5999 before its QEMU actually binds.
_RVM_PORTS = range(6100, 6200)


def _boot_options(spec: VmSpec, template_id: str = "") -> tuple[list[str], bool]:
    if template_id:
        template = next((t for t in list_templates() if t.id == template_id), None)
        if template is None:
            raise VmError(f"Missing template {template_id} for {spec.base_image}")
    else:
        template = next((t for t in list_templates() if t.vm_name == spec.base_image), None)
    if not template:
        return [], False
    if template.firmware != "uefi" or any(arg == "-bios" or "pflash" in arg for arg in spec.extra_qemu_args):
        return [], template.is_windows
    if not template.efi_code or not template.efi_vars:
        raise VmError(f"Missing UEFI firmware paths for {spec.base_image}")
    # Keep NVRAM writes private to this boot, just like the disposable disk overlay.
    return [
        "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={template.efi_code}",
        "-drive", f"if=pflash,unit=1,format=raw,snapshot=on,file={template.efi_vars}",
    ], template.is_windows


def _boot_error(record: RuntimeRecord, code: int | None) -> str:
    if record.qmp_socket:
        try:
            with Path(record.qmp_socket).with_suffix(".log").open("rb") as log:
                log.seek(max(0, log.seek(0, os.SEEK_END) - 4096))
                for line in log:
                    if b"-vnc" in line and b"Address already in use" in line:
                        return f"VNC port {record.vnc_port} is already in use. Launch a new RVM."
        except OSError:
            pass
    return f"QEMU exited before the guest was ready. Exit code {code}."


def _success_message(action: str, record: RuntimeRecord, spec: VmSpec) -> str:
    if action == "vm.reset":
        return f"Reset {record.name}. Started again from {spec.base_image}."
    return (
        f"Started {record.name} from {spec.base_image} "
        f"with {spec.cpus} CPU and {spec.memory_mb} MB."
    )


def _failure_message(action: str, exc: Exception) -> str:
    if action == "vm.reset":
        return f"Reset failed: {exc}"
    return f"Start failed: {exc}"
_ACTIVE = {"pending", "starting", "booting", "ready"}


class VmManager:
    def __init__(self, config: SystemConfig, history: HistoryStore | None = None, *,
                 catalog: Callable[[], ImageCatalog] | None = None) -> None:
        self.devices = None
        self._catalog = catalog
        self._config = config
        self._history = history
        self._records: dict[str, RuntimeRecord] = {}
        self._specs: dict[str, VmSpec] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._expirations: dict[str, asyncio.Task] = {}
        self._lifecycle_locks: dict[str, asyncio.Lock] = {}
        self._generations: dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._qmp_locks: dict[str, asyncio.Lock] = {}

    def live_subjects(self) -> list[tuple[str, str, int]]:
        """VMs still in this process, with the generation of their current boot."""
        return [
            ("vm", record.id, self._generations.get(record.id, 0))
            for record in self._records.values()
        ]

    def list(self) -> list[RuntimeRecord]:
        return list(self._records.values())

    def get(self, vm_id: str) -> RuntimeRecord:
        try:
            return self._records[vm_id]
        except KeyError as exc:
            raise VmNotFound(f"vm not found: {vm_id}") from exc

    def host_view(self) -> HostResources:
        processes = [("virthouse", os.getpid())]
        processes.extend(
            (record.name, record.pid)
            for record in self._records.values()
            if record.pid and record.status in _ACTIVE
        )
        return read_host_view(self._config, processes)

    async def qmp_view(self, vm_id: str) -> QmpView:
        record = self.get(vm_id)
        if record.qmp_socket is None:
            raise VmError("qmp socket is not open")
        async with self._qmp_lock(vm_id):
            try:
                view = await qmp_mod.snapshot(Path(record.qmp_socket))
            except (OSError, TimeoutError, ConnectionError, RuntimeError, asyncio.TimeoutError) as exc:
                raise VmError(f"qmp query failed: {exc}") from exc
        if record.qga_socket:
            view.guest_agent = await qmp_mod.guest_agent_up(Path(record.qga_socket))
        return view

    async def qmp_execute(self, vm_id: str, line: str) -> QmpCommandResult:
        record = self.get(vm_id)
        if record.qmp_socket is None or record.status not in {"booting", "ready"}:
            raise VmError("qmp socket is not open")
        async with self._qmp_lock(vm_id):
            try:
                output = await qmp_mod.execute(Path(record.qmp_socket), line)
            except (OSError, TimeoutError, ConnectionError, RuntimeError, asyncio.TimeoutError, ValueError, json.JSONDecodeError) as exc:
                raise VmError(str(exc)) from exc
        return QmpCommandResult(output=output)

    def _next_generation(self, vm_id: str) -> int:
        generation = self._generations.get(vm_id, 0) + 1
        self._generations[vm_id] = generation
        return generation

    def _note(
        self,
        *,
        level: str,
        action: str,
        subject_kind: str,
        message: str,
        subject_id: str | None = None,
        subject_name: str | None = None,
        generation: int = 0,
        detail: dict[str, object] | None = None,
    ) -> None:
        if self._history is None:
            return
        try:
            self._history.record(
                level=level,
                action=action,
                subject_kind=subject_kind,
                message=message,
                subject_id=subject_id,
                subject_name=subject_name,
                generation=generation,
                detail=detail,
            )
        except Exception:
            logger.exception("history record failed")

    def _qmp_lock(self, vm_id: str) -> asyncio.Lock:
        lock = self._qmp_locks.get(vm_id)
        if lock is None:
            lock = asyncio.Lock()
            self._qmp_locks[vm_id] = lock
        return lock

    def status(self, vm_id: str) -> VmStatusView:
        record = self.get(vm_id)
        return VmStatusView(
            id=record.id,
            status=record.status,
            ready=record.status == "ready",
            error=record.error,
        )

    async def start(self, spec: VmSpec, *, reservation: tuple[str, str] | None = None) -> RuntimeRecord:
        device_args = ()
        try:
            self._reject_unsupported(spec)
            async with self._lock:
                self._ensure_capacity(spec)
                base = self._resolve_base(spec.base_image)
                record = self._new_record(spec)
                if reservation:
                    device = self.devices.claim(*reservation, record.id)
                    record.device_id = device.id
                    device_args = device.args
                self._records[record.id] = record
                self._specs[record.id] = spec
                self._lifecycle_locks[record.id] = asyncio.Lock()
        except VmError as exc:
            self._note(
                level="error",
                action="vm.start",
                subject_kind="vm",
                subject_name=spec.name,
                message=str(exc),
                detail={"base_image": spec.base_image, "cpus": spec.cpus, "memory_mb": spec.memory_mb},
            )
            raise
        try:
            await self._boot(record, spec, base, action="vm.start", device_args=device_args)
        except asyncio.CancelledError:
            await self._discard(record)
            raise
        except Exception as exc:
            logger.exception("start vm %s failed", record.id)
            await self._discard(record)
            raise VmError(str(exc)) from exc
        return record

    def _lifecycle_lock(self, vm_id: str) -> asyncio.Lock:
        # Serialize expiry, manual deletion and reset for this VM only.
        try:
            return self._lifecycle_locks[vm_id]
        except KeyError as exc:
            raise VmNotFound(f"vm not found: {vm_id}") from exc

    async def _expire(self, vm_id: str, deadline: float) -> None:
        try:
            await asyncio.sleep(deadline - asyncio.get_running_loop().time())
            await self.delete(vm_id, expired=True)
        except VmNotFound:
            pass
        except Exception:
            logger.exception("auto-destroy vm %s failed", vm_id)

    async def delete(self, vm_id: str, *, expired: bool = False) -> None:
        async with self._lifecycle_lock(vm_id):
            record = self.get(vm_id)
            generation = self._generations.get(vm_id, 0)
            await self._discard(record)
        logger.info("delete vm %s", vm_id)
        self._note(
            level="information",
            action="vm.delete",
            subject_kind="vm",
            subject_id=record.id,
            subject_name=record.name,
            generation=generation,
            message=(f"Auto-destroyed {record.name} after {record.auto_destroy_minutes} minutes and deleted its overlay."
                     if expired else f"Stopped {record.name} and deleted its overlay."),
            detail={"overlay": record.overlay},
        )

    async def reset(self, vm_id: str) -> RuntimeRecord:
        async with self._lifecycle_lock(vm_id):
            return await self._reset(vm_id)

    async def _reset(self, vm_id: str) -> RuntimeRecord:
        record = self.get(vm_id)
        if record.device_id:
            raise VmError("End the device job and reserve again to restart.")
        spec = self._specs[vm_id]
        base = self._resolve_base(spec.base_image)
        logger.info("reset vm %s", vm_id)
        await self._stop_task(vm_id)
        await self._stop_process(record)
        self._delete_files(record)
        record.error = None
        record.pid = None
        try:
            record.vnc_port = self._next_vnc_port()
            record.ssh_port = self._next_ssh_port()
            await self._boot(record, spec, base, action="vm.reset")
        except Exception as exc:
            record.status = "failed"
            record.error = str(exc)
            raise VmError(str(exc)) from exc
        return record

    async def shutdown(self) -> None:
        for vm_id in list(self._records):
            try:
                await self.delete(vm_id)
            except VmNotFound:
                pass  # The timer expired while another VM was stopping.

    async def _boot(self, record: RuntimeRecord, spec: VmSpec, base: Path, *, action: str,
                    device_args: tuple[str, ...] = ()) -> None:
        record.status = "starting"
        generation = self._next_generation(record.id)
        logger.info("%s vm %s name=%s base=%s", action, record.id, spec.name, spec.base_image)
        overlay = Path(record.overlay or "")
        qmp_socket = Path(record.qmp_socket or "")
        try:
            overlay_mod.create_overlay(base, overlay)
            qmp_socket.parent.mkdir(parents=True, exist_ok=True)
            kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
            if not kvm:
                logger.warning("Cannot access /dev/kvm; using slower TCG for %s", record.id)
            images = self._catalog().images if self._catalog else []
            image = next((i for i in images if i.file == spec.base_image), None)
            record.managed_ssh = image.managed_ssh if image and image.status == "usable" else None
            firmware, sata = _boot_options(spec, image.template_id if image else "")
            proc = process_mod.spawn(
                process_mod.qemu_argv(
                    self._config.qemu.binary,
                    record,
                    firmware + spec.extra_qemu_args + list(device_args),
                    kvm=kvm,
                    sata=sata,
                ),
                qmp_socket.with_suffix(".log"),
            )
            self._procs[record.id] = proc
            record.pid = proc.pid
            record.started_at = datetime.now(timezone.utc)
            started = asyncio.get_running_loop().time()
        except Exception as exc:
            self._note(
                level="error",
                action=action,
                subject_kind="vm",
                subject_id=record.id,
                subject_name=record.name,
                generation=generation,
                message=_failure_message(action, exc),
                detail={"error": str(exc)},
            )
            await self._stop_process(record)
            self._delete_files(record)
            raise
        self._note(
            level="information",
            action=action,
            subject_kind="vm",
            subject_id=record.id,
            subject_name=record.name,
            generation=generation,
            message=_success_message(action, record, spec),
            detail={
                "base_image": spec.base_image,
                "cpus": spec.cpus,
                "memory_mb": spec.memory_mb,
                "overlay": record.overlay,
                "guest_ip": record.guest_ip,
            },
        )
        record.status = "booting"
        self._tasks[record.id] = asyncio.create_task(self._watch(record))
        # The readiness watcher exits as soon as the guest is ready.
        if spec.auto_destroy_minutes:
            deadline = started + spec.auto_destroy_minutes * 60
            self._expirations[record.id] = asyncio.create_task(self._expire(record.id, deadline))

    def _new_record(self, spec: VmSpec) -> RuntimeRecord:
        vm_id = uuid.uuid4().hex[:12]
        ordinal = next_ordinal(
            self._config.network.subnet_base,
            {record.subnet for record in self._records.values() if record.subnet},
        )
        subnet, gateway, guest_ip = assign_subnet(self._config.network.subnet_base, ordinal)
        return RuntimeRecord(
            id=vm_id,
            name=spec.name,
            status="pending",
            base_image=spec.base_image,
            cpus=spec.cpus,
            memory_mb=spec.memory_mb,
            auto_destroy_minutes=spec.auto_destroy_minutes,
            overlay=str(Path(self._config.paths.overlays) / f"{vm_id}.qcow2"),
            qmp_socket=str(Path(self._config.paths.qmp) / f"{vm_id}.sock"),
            qga_socket=str(Path(self._config.paths.qmp) / f"{vm_id}.qga.sock"),
            vnc_port=self._next_vnc_port(),
            ssh_port=self._next_ssh_port(),
            subnet=subnet,
            gateway=gateway,
            guest_ip=guest_ip,
        )

    def _reject_unsupported(self, spec: VmSpec) -> None:
        if any("vfio-pci" in arg or "usb-host" in arg for arg in spec.extra_qemu_args):
            raise VmError("Reserve a device instead of passing raw host device arguments.")
        if spec.passthrough:
            raise VmError("passthrough is not implemented")
        if spec.ready_check != "basic":
            raise VmError(f"ready check {spec.ready_check!r} is not implemented")

    def _ensure_capacity(self, spec: VmSpec) -> None:
        active = [record for record in self._records.values() if record.status in _ACTIVE]
        host_memory, host_cpus = read_host_resources()
        ensure_capacity(
            spec,
            self._config,
            host_memory_mb=host_memory,
            host_cpus=host_cpus,
            used_memory_mb=sum(record.memory_mb for record in active),
            used_cpus=sum(record.cpus for record in active),
        )

    def _resolve_base(self, base_image: str) -> Path:
        if Path(base_image).name != base_image or base_image in {"", ".", ".."}:
            raise VmError(f"base image not found: {base_image}")
        root = Path(self._config.paths.bases).resolve()
        candidate = (root / base_image).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise VmError(f"base image not found: {base_image}")
        return candidate

    def _next_vnc_port(self) -> int:
        used = {record.vnc_port for record in self._records.values() if record.vnc_port}
        return self._free_port(_RVM_PORTS, used, "VNC")

    def _next_ssh_port(self) -> int:
        used = {r.ssh_port for r in self._records.values() if r.ssh_port and r.status in _ACTIVE}
        return self._free_port(range(22000, 23000), used, "SSH")

    @staticmethod
    def _free_port(ports: range, used: set[int], service: str) -> int:
        for port in ports:
            if port in used:
                continue
            with socket.socket() as probe:
                try:
                    probe.bind(("127.0.0.1", port))
                except OSError:
                    continue
                return port
        raise VmError(f"No {service} port is available for an RVM.")

    async def _watch(self, record: RuntimeRecord) -> None:
        loop = asyncio.get_running_loop()
        started = loop.time()
        limit = self._config.timeouts.basic_ready_sec
        spec = self._specs.get(record.id)
        if spec is not None and spec.ready_timeout_sec is not None:
            limit = spec.ready_timeout_sec
        try:
            while True:
                proc = self._procs.get(record.id)
                if proc is None or proc.poll() is not None:
                    if record.device_id and proc is not None:
                        self.devices.release_vm(record.id)
                    record.status = "failed"
                    record.pid = None
                    record.started_at = None
                    code = None if proc is None else proc.returncode
                    record.error = _boot_error(record, code)
                    logger.info("vm %s qemu exited", record.id)
                    self._note(
                        level="error",
                        action="vm.exit",
                        subject_kind="vm",
                        subject_id=record.id,
                        subject_name=record.name,
                        generation=self._generations.get(record.id, 0),
                        message=record.error,
                        detail={"exit_code": code},
                    )
                    return
                if await self._basic_ready(record):
                    record.status = "ready"
                    record.error = None
                    logger.info("vm %s ready", record.id)
                    where = f" at {record.guest_ip}" if record.guest_ip else ""
                    self._note(
                        level="information",
                        action="vm.ready",
                        subject_kind="vm",
                        subject_id=record.id,
                        subject_name=record.name,
                        generation=self._generations.get(record.id, 0),
                        message=f"Guest is ready{where}.",
                        detail={"guest_ip": record.guest_ip, "vnc_port": record.vnc_port},
                    )
                    return
                if loop.time() - started > limit:
                    await self._mark_timeout(record)
                    return
                await asyncio.sleep(0.5 if loop.time() - started < 10 else 2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            record.status = "failed"
            record.error = str(exc)
            logger.exception("watch vm %s failed", record.id)
            self._note(
                level="error",
                action="vm.exit",
                subject_kind="vm",
                subject_id=record.id,
                subject_name=record.name,
                generation=self._generations.get(record.id, 0),
                message=f"Watch failed: {exc}",
                detail={"error": str(exc)},
            )

    async def _basic_ready(self, record: RuntimeRecord) -> bool:
        if record.qmp_socket is None or record.vnc_port is None:
            return False
        try:
            status = await qmp_mod.query_status(Path(record.qmp_socket))
        except (OSError, TimeoutError, ConnectionError, RuntimeError, asyncio.TimeoutError):
            return False
        if status != "running":
            return False
        try:
            _reader, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", record.vnc_port),
                timeout=1,
            )
        except (OSError, TimeoutError, asyncio.TimeoutError):
            return False
        writer.close()
        await writer.wait_closed()
        return True

    async def _mark_timeout(self, record: RuntimeRecord) -> None:
        logger.info("vm %s basic ready timeout", record.id)
        self._note(
            level="error",
            action="vm.start",
            subject_kind="vm",
            subject_id=record.id,
            subject_name=record.name,
            generation=self._generations.get(record.id, 0),
            message="Start failed: basic ready timed out.",
        )
        await self._stop_process(record)
        self._delete_files(record)
        record.status = "timeout"
        record.error = "basic ready timeout"
        record.pid = None

    async def _discard(self, record: RuntimeRecord) -> None:
        await self._stop_task(record.id)
        await self._stop_process(record)
        self._delete_files(record)
        self._records.pop(record.id, None)
        self._specs.pop(record.id, None)
        self._generations.pop(record.id, None)
        self._lifecycle_locks.pop(record.id, None)

    async def _stop_task(self, vm_id: str) -> None:
        expiry = self._expirations.pop(vm_id, None)
        if expiry is not None and expiry is not asyncio.current_task():
            expiry.cancel()
        task = self._tasks.pop(vm_id, None)
        if task is None or task is asyncio.current_task():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _stop_process(self, record: RuntimeRecord) -> None:
        proc = self._procs.get(record.id)
        if proc is not None and proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            try:
                await asyncio.to_thread(proc.wait, 5)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait)
        self._procs.pop(record.id, None)
        if record.device_id:
            self.devices.release_vm(record.id)
        record.pid = None
        record.started_at = None

    def _delete_files(self, record: RuntimeRecord) -> None:
        if record.overlay:
            overlay_mod.delete_overlay(Path(record.overlay))
        if record.qmp_socket:
            socket_path = Path(record.qmp_socket)
            if socket_path.exists():
                socket_path.unlink()
            log_path = socket_path.with_suffix(".log")
            if log_path.is_file():
                log_path.unlink()
        if record.qga_socket:
            qga_path = Path(record.qga_socket)
            if qga_path.exists():
                qga_path.unlink()
        self._qmp_locks.pop(record.id, None)
