"""Run Packer and keep a screenshot each time its display changes."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from virthouse.build.capture import capture_display
from virthouse.build.errors import BuildError, BuildNotFound
from virthouse.build.models import BuildView, ShotView
from virthouse.build.screen import (
    Storyboard,
    consider_frame,
    free_vnc_port,
    instrument_hcl,
    safe_name,
    step_label,
)

logger = logging.getLogger(__name__)

StatusHook = Callable[[str, str], None]


@dataclass
class _Run:
    id: str
    name: str
    status: str
    output_directory: str
    directory: Path
    hcl_path: Path
    qmp_socket: Path
    vnc_port: int
    log: list[str] = field(default_factory=list)
    shots: list[dict[str, str]] = field(default_factory=list)
    label: str = ""
    error: str | None = None
    board: Storyboard = field(default_factory=Storyboard)
    proc: asyncio.subprocess.Process | None = None
    child_pid: int | None = None
    cancel: bool = False
    noted: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    history: object | None = None
    on_status: StatusHook | None = None


class BuildRunner:
    """One Packer at a time. Screenshots stay on disk for this process."""

    def __init__(
        self,
        packer: str = "packer",
        capture=capture_display,
        interval: float = 2.0,
        keep_every: float = 12.0,
        max_shots: int = 80,
    ) -> None:
        self.packer = packer
        self.capture = capture
        self.interval = interval
        self.keep_every = keep_every
        self.max_shots = max_shots
        self._runs: dict[str, _Run] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._binary = ""

    def list(self) -> list[BuildView]:
        return [self.view(run) for run in reversed(self._runs.values())]

    def get(self, run_id: str) -> BuildView:
        return self.view(self._require(run_id))

    def view(self, run: _Run) -> BuildView:
        display_up = run.status == "running" and run.qmp_socket.exists()
        return BuildView(
            id=run.id,
            name=run.name,
            status=run.status,
            output_directory=run.output_directory,
            label=run.label,
            frame=run.board.frame,
            vnc_port=run.vnc_port if display_up else None,
            error=run.error,
            log=list(run.log[-200:]),
            shots=[ShotView(**shot) for shot in run.shots],
        )

    def live_vnc_port(self, run_id: str) -> int | None:
        """Return the QEMU VNC port once the display is up, or None."""
        run = self._runs.get(run_id)
        if run is None:
            return None
        return self.view(run).vnc_port

    def screen_path(self, run_id: str, name: str) -> Path | None:
        """Return a screenshot file inside this run, or None."""
        run = self._runs.get(run_id)
        if run is None:
            return None
        if name == "latest.png":
            return run.directory / "latest.png"
        if len(name) == 8 and name.endswith(".png") and name[:4].isdigit():
            return run.directory / "shots" / name
        return None

    async def start(
        self,
        *,
        name: str,
        hcl: str,
        work: Path,
        history: object | None = None,
        on_status: StatusHook | None = None,
    ) -> BuildView:
        """Write the template and start Packer. The display is captured afterwards."""
        leaf = safe_name(name)
        if any(run.status == "running" for run in self._runs.values()):
            raise BuildError("A pack is already running.")
        self._binary = self._resolve_packer()
        output = work / leaf
        if output.exists() and (not output.is_dir() or any(output.iterdir())):
            raise BuildError(f"Packer will not write into {output} because it is not empty.")
        run_id = uuid.uuid4().hex
        directory = work / ".runs" / run_id
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "shots").mkdir()
        qmp_socket = directory / "packer.qmp"
        hcl_path = directory / "template.pkr.hcl"
        vnc_port = free_vnc_port()
        hcl_path.write_text(instrument_hcl(hcl, qmp_socket, vnc_port), encoding="utf-8")
        # #region agent log
        try:
            import json as _json

            _written = hcl_path.read_text(encoding="utf-8")
            _boot = ""
            if "boot_command" in _written:
                _boot = _written.split("boot_command", 1)[1][:400]
            _payload = {
                "sessionId": "2a8887",
                "runId": run_id,
                "hypothesisId": "A,B,C",
                "location": "runner.py:start",
                "message": "packer hcl flags at start",
                "data": {
                    "name": leaf,
                    "has_efibootmgr": "efibootmgr" in _written,
                    "has_cd_bootindex0": "ide-cd.bootindex=0" in _written,
                    "has_disk_bootindex1": "virtio-blk-pci.bootindex=1" in _written,
                    "has_cd_bootindex2": "ide-cd.bootindex=2" in _written,
                    "boot_cmd_has_backslash_semi": "nocloud-net\\;s=" in _written
                    or "nocloud-net\\\\;s=" in _written,
                    "boot_cmd_has_clean_semi": "nocloud-net;s=" in _written
                    and "nocloud-net\\;s=" not in _written,
                    "boot_cmd_has_quoted_ds": 'ds="nocloud-net;s=' in _written
                    or "ds=\\\"nocloud-net;s=" in _written,
                    "has_libncurses5_dev": "libncurses5-dev" in _written,
                    "has_libncurses_dev": "libncurses-dev" in _written,
                    "late_commands_snippet": (
                        _written.split("late-commands:", 1)[1][:350]
                        if "late-commands:" in _written
                        else ""
                    ),
                    "boot_snippet": _boot[:300],
                },
                "timestamp": int(time.time() * 1000),
            }
            with open(
                "/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-2a8887.log",
                "a",
                encoding="utf-8",
            ) as _df:
                _df.write(_json.dumps(_payload) + "\n")
        except Exception:
            pass
        # #endregion
        run = _Run(
            id=run_id,
            name=leaf,
            status="running",
            output_directory=str(output),
            directory=directory,
            hcl_path=hcl_path,
            qmp_socket=qmp_socket,
            vnc_port=vnc_port,
            history=history,
            on_status=on_status,
        )
        self._runs[run_id] = run
        self._note(run, "information", "build.started", f"Packer started {leaf}.")
        task = asyncio.create_task(self._follow(run))
        self._tasks[run_id] = task
        task.add_done_callback(lambda _task, key=run_id: self._tasks.pop(key, None))
        return self.view(run)

    async def cancel(self, run_id: str) -> BuildView:
        run = self._require(run_id)
        if run.status != "running":
            raise BuildError("This pack is not running.")
        run.cancel = True
        self._stop_process(run)
        return self.view(run)

    async def shutdown(self) -> None:
        for run in list(self._runs.values()):
            if run.status == "running":
                run.cancel = True
                self._stop_process(run)
        tasks = list(self._tasks.values())
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=2)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def _follow(self, run: _Run) -> None:
        try:
            if run.cancel:
                run.status = "cancelled"
                return
            code, text = await self._exec(run, "init", run.hcl_path.name)
            self._append(run, text)
            if run.cancel:
                run.status = "cancelled"
                return
            if code != 0:
                run.status = "failed"
                run.error = run.log[-1] if run.log else "packer init failed."
                return
            run.proc = await asyncio.create_subprocess_exec(
                self._binary,
                "build",
                "-color=false",
                run.hcl_path.name,
                cwd=run.directory,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            if run.cancel:
                self._stop_process(run)
            exit_code = await self._pump(run)
            if run.cancel:
                run.status = "cancelled"
            elif exit_code == 0:
                run.status = "done"
            else:
                run.status = "failed"
                run.error = run.log[-1] if run.log else f"packer exited {exit_code}."
        except Exception as exc:
            logger.exception("pack %s failed", run.name)
            run.status = "cancelled" if run.cancel else "failed"
            run.error = run.error or str(exc) or "Packer failed."
        finally:
            if run.status == "running":
                run.status = "failed"
                run.error = run.error or "Packer stopped."
            # #region agent log
            try:
                import json as _json

                _h = run.hcl_path.read_text(encoding="utf-8") if run.hcl_path.exists() else ""
                _log = "\n".join(run.log)
                _payload = {
                    "sessionId": "2a8887",
                    "runId": run.id,
                    "hypothesisId": "A,B,D",
                    "location": "runner.py:finish",
                    "message": "packer run finished",
                    "data": {
                        "name": run.name,
                        "status": run.status,
                        "error": (run.error or "")[:240],
                        "has_efibootmgr": "efibootmgr" in _h,
                        "has_cd_bootindex0": "ide-cd.bootindex=0" in _h,
                        "has_disk_bootindex1": "virtio-blk-pci.bootindex=1" in _h,
                        "has_cd_bootindex2": "ide-cd.bootindex=2" in _h,
                        "ssh_connected": "Connected to SSH!" in _log
                        or "Connected to SSH" in _log,
                        "ssh_timeout": "Timeout waiting for SSH" in _log,
                        "shot_count": len(run.shots),
                        "last_label": run.label[:120],
                    },
                    "timestamp": int(time.time() * 1000),
                }
                with open(
                    "/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-2a8887.log",
                    "a",
                    encoding="utf-8",
                ) as _df:
                    _df.write(_json.dumps(_payload) + "\n")
            except Exception:
                pass
            # #endregion
            self._finish_note(run)
            self._record_status(run)

    async def _exec(self, run: _Run, *args: str) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            self._binary,
            *args,
            cwd=run.directory,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        run.child_pid = proc.pid
        try:
            out, _err = await proc.communicate()
        finally:
            run.child_pid = None
        return proc.returncode or 0, out.decode(errors="replace")

    async def _pump(self, run: _Run) -> int:
        assert run.proc is not None and run.proc.stdout is not None
        while True:
            try:
                line = await asyncio.wait_for(run.proc.stdout.readline(), self.interval)
            except asyncio.TimeoutError:
                if run.qmp_socket.exists():
                    await self._grab(run)
                if run.proc.returncode is not None:
                    break
                continue
            if not line:
                break
            self._append(run, line.decode(errors="replace"))
            if run.qmp_socket.exists():
                await self._grab(run)
        rest = await run.proc.stdout.read()
        if rest:
            self._append(run, rest.decode(errors="replace"))
        if run.qmp_socket.exists():
            await self._grab(run)
        return await run.proc.wait()

    async def _grab(self, run: _Run) -> None:
        tmp = run.directory / "frame.png"
        async with run.lock:
            try:
                await self.capture(run.qmp_socket, tmp)
                payload = tmp.read_bytes() if tmp.is_file() else b""
            except Exception:
                logger.info("screendump failed for %s", run.name, exc_info=True)
                return
            finally:
                tmp.unlink(missing_ok=True)
        if not payload:
            return
        (run.directory / "latest.png").write_bytes(payload)
        label = run.label or "Display"
        if consider_frame(
            run.board,
            payload,
            label,
            time.monotonic(),
            keep_every=self.keep_every,
            max_shots=self.max_shots,
        ):
            shot_id = f"{run.board.kept:04d}"
            (run.directory / "shots" / f"{shot_id}.png").write_bytes(payload)
            run.shots.append({
                "id": shot_id,
                "at": datetime.now(timezone.utc).isoformat(),
                "label": label,
            })

    def _append(self, run: _Run, text: str) -> None:
        for line in text.splitlines():
            cleaned = line.rstrip()
            if not cleaned:
                continue
            run.log.append(cleaned)
            label = step_label(cleaned)
            if label:
                run.label = label
        del run.log[:-500]

    def _require(self, run_id: str) -> _Run:
        run = self._runs.get(run_id)
        if run is None:
            raise BuildNotFound(f"pack not found: {run_id}")
        return run

    def _resolve_packer(self) -> str:
        found = shutil.which(self.packer)
        if found:
            return found
        candidate = Path(self.packer)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise BuildError("packer is not on PATH. Install Packer, then run this again.")

    def _stop_process(self, run: _Run) -> None:
        proc = run.proc
        if proc is not None and proc.returncode is None and proc.pid:
            self._stop_process_pid(proc.pid)
            return
        if run.child_pid:
            self._stop_process_pid(run.child_pid)

    def _stop_process_pid(self, pid: int) -> None:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return

    def _note(self, run: _Run, level: str, action: str, message: str) -> None:
        history = run.history
        record = getattr(history, "record", None)
        if record is None:
            return
        try:
            record(
                level=level,
                action=action,
                subject_kind="build",
                subject_id=run.id,
                subject_name=run.name,
                message=message,
            )
        except Exception:
            logger.exception("history record failed")

    def _finish_note(self, run: _Run) -> None:
        if run.noted:
            return
        run.noted = True
        if run.status == "done":
            self._note(run, "information", "build.finished", f"Packer wrote the disk for {run.name}.")
        elif run.status == "cancelled":
            self._note(run, "warning", "build.cancelled", f"Packer was stopped for {run.name}.")
        else:
            detail = f" {run.error}" if run.error else ""
            self._note(run, "error", "build.failed", f"Packer failed for {run.name}.{detail}")

    def _record_status(self, run: _Run) -> None:
        if run.on_status is None or run.status == "running":
            return
        try:
            run.on_status(run.name, run.status)
        except Exception:
            logger.exception("build catalog update failed for %s", run.name)
