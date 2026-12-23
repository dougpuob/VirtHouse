"""Run Packer and keep a screenshot each time its display changes."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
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

# #region agent log
_DEBUG_LOG = Path("/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-96c5a3.log")
_WATCH = (
    "typing",
    "waiting for ssh",
    "ssh handshake",
    "error",
    "http",
    "timeout",
    "autoinstall",
    "starting vm",
    "qemu",
    "connected",
    "provisioning",
    "gracefully shutting",
)


def _agent_log(hypothesis_id: str, location: str, message: str, data: dict | None = None) -> None:
    payload = {
        "sessionId": "96c5a3",
        "hypothesisId": hypothesis_id,
        "location": location,
        "message": message,
        "data": data or {},
        "timestamp": int(time.time() * 1000),
    }
    try:
        with _DEBUG_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, default=str) + "\n")
    except Exception:
        pass


# #endregion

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
    iso: str = ""
    template: str = ""
    started_at: str = ""
    finished_at: str = ""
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
    stages: list[dict] = field(default_factory=list)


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
            iso=run.iso,
            template=run.template,
            started_at=run.started_at,
            finished_at=run.finished_at,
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
        files: dict[str, str] | None = None,
        extra_qemuargs: list[list[str]] | None = None,
        iso: str = "",
        template: str = "",
        overwrite: bool = False,
    ) -> BuildView:
        """Write the template and start Packer. The display is captured afterwards."""
        leaf = safe_name(name)
        if any(run.status == "running" for run in self._runs.values()):
            raise BuildError("A pack is already running.")
        self._binary = self._resolve_packer()
        output = work / leaf
        if overwrite and output.exists():
            raise BuildError("Overwriting an existing build is disabled. Choose another name.")
        if output.exists() and (not output.is_dir() or any(output.iterdir())):
            raise BuildError(f"Packer will not write into {output} because it is not empty.")
        run_id = uuid.uuid4().hex
        directory = work / ".runs" / run_id
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        (directory / 'logs').mkdir()
        (directory / "shots").mkdir()
        for filename, body in (files or {}).items():
            leaf_name = Path(filename).name
            if not leaf_name or leaf_name in {".", ".."}:
                continue
            (directory / leaf_name).write_text(body, encoding="utf-8")
        qmp_socket = directory / "packer.qmp"
        hcl_path = directory / "template.pkr.hcl"
        vnc_port = free_vnc_port()
        written = instrument_hcl(hcl, qmp_socket, vnc_port, extra_qemuargs)
        hcl_path.write_text(written, encoding="utf-8")
        for block in re.findall(r'provisioner "powershell" \{\s+timeout = "\d+m"\s+inline = \[\n(.*?)\n    \]', written, re.S):
            stage = re.search(r"\$stage = '([a-zA-Z0-9_-]+)'", block)
            if stage:
                scripts = directory / 'provisioning'
                scripts.mkdir(exist_ok=True)
                script = '\n'.join(json.loads(line.strip().rstrip(',')) for line in block.splitlines())
                (scripts / (stage[1] + '.ps1')).write_text(script + '\n', encoding='utf-8')
        # #region agent log
        _agent_log(
            "D",
            "runner.py:start",
            "packer run directory ready",
            {
                "run_id": run_id,
                "name": leaf,
                "output": str(output),
                "vnc_port": vnc_port,
                "has_boot_command": "boot_command" in written,
                "has_nocloud": "nocloud-net" in written,
                "has_efi_boot": "efi_boot" in written,
                "has_virtio_bootindex": "virtio-blk-pci.bootindex=1" in written,
                "has_cd_bootindex2": "ide-cd.bootindex=2" in written,
                "extra_qemuargs": extra_qemuargs or [],
            },
        )
        # #endregion
        run = _Run(
            id=run_id,
            name=leaf,
            status="running",
            output_directory=str(output),
            directory=directory,
            iso=iso,
            template=template,
            started_at=datetime.now(timezone.utc).isoformat(),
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

    def delete(self, run_id: str) -> _Run:
        run = self._require(run_id)
        if run.status == "running":
            raise BuildError("Stop the install before removing it.")
        self._runs.pop(run_id, None)
        if run.directory.exists():
            shutil.rmtree(run.directory, ignore_errors=True)
        if run.status != "done":
            output = Path(run.output_directory)
            if output.exists():
                if output.is_dir():
                    shutil.rmtree(output, ignore_errors=True)
                else:
                    output.unlink(missing_ok=True)
        return run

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
        exit_code = None
        try:
            if run.cancel:
                run.status = "cancelled"
                return
            code, text = await self._exec(run, "init", run.hcl_path.name)
            self._append(run, text)
            if run.cancel:
                run.status = "cancelled"
                return
            # #region agent log
            _agent_log(
                "D",
                "runner.py:_follow",
                "packer init finished",
                {"run_id": run.id, "name": run.name, "code": code, "tail": run.log[-8:]},
            )
            # #endregion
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
            # #region agent log
            _agent_log(
                "C",
                "runner.py:_follow",
                "packer build finished",
                {
                    "run_id": run.id,
                    "name": run.name,
                    "status": run.status,
                    "exit_code": exit_code,
                    "error": run.error,
                    "shots": len(run.shots),
                    "label": run.label,
                    "tail": run.log[-12:],
                },
            )
            # #endregion
        except Exception as exc:
            logger.exception("pack %s failed", run.name)
            run.status = "cancelled" if run.cancel else "failed"
            run.error = run.error or str(exc) or "Packer failed."
        finally:
            if run.status == "running":
                run.status = "failed"
                run.error = run.error or "Packer stopped."
            run.finished_at = datetime.now(timezone.utc).isoformat()
            if run.stages and 'finished_at' not in run.stages[-1]:
                run.stages[-1].update(finished_at=run.finished_at, status=run.status)
            try:
                (run.directory / 'result.json').write_text(json.dumps({
                    'name': run.name, 'status': run.status, 'exit_code': exit_code,
                    'started_at': run.started_at, 'finished_at': run.finished_at,
                    'error': run.error, 'stages': run.stages,
                }, indent=2), encoding='utf-8')
            except OSError:
                logger.exception('Cannot save build result for %s', run.name)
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
        capture = asyncio.create_task(self._capture_loop(run))
        try:
            while line := await run.proc.stdout.readline():
                self._append(run, line.decode(errors='replace'))
            return await run.proc.wait()
        finally:
            capture.cancel()
            await asyncio.gather(capture, return_exceptions=True)

    async def _capture_loop(self, run: _Run) -> None:
        while True:
            if run.qmp_socket.exists():
                await self._grab(run)
            await asyncio.sleep(self.interval)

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
            now = datetime.now(timezone.utc).isoformat()
            marker = re.search(r'VH_STAGE ([a-zA-Z0-9_-]+) (START|OK|FAILED)\b', cleaned)
            if marker and marker[2] == 'START':
                run.stages.append({'name': marker[1], 'started_at': now})
            paths = [run.directory / 'packer.log']
            if run.stages and 'finished_at' not in run.stages[-1]:
                stage = run.stages[-1]
                paths.append(run.directory / 'logs' / (stage['name'] + '.log'))
                if marker and marker[1] == stage['name'] and marker[2] != 'START':
                    stage.update(status=marker[2], finished_at=now, exit_code=0 if marker[2] == 'OK' else 1)
            for path in paths:
                try:
                    with path.open('a', encoding='utf-8') as log:
                        log.write(f'{now} {cleaned}\n')
                except OSError:
                    logger.exception('Cannot save Packer log for %s', run.name)
            label = step_label(cleaned)
            if label:
                run.label = label
            # #region agent log
            low = cleaned.lower()
            if any(token in low for token in _WATCH):
                hid = "A"
                if "ssh" in low:
                    hid = "C"
                elif "http" in low or "autoinstall" in low:
                    hid = "B"
                elif "error" in low or "timeout" in low:
                    hid = "C"
                elif "bootindex" in low or "efi" in low:
                    hid = "E"
                _agent_log(
                    hid,
                    "runner.py:_append",
                    "packer line",
                    {"run_id": run.id, "label": run.label, "line": cleaned[:400]},
                )
            # #endregion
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
