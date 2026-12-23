"""Token-owned disposable VMs. Only the guest worker receives CLI payloads."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
from pathlib import Path
import signal
import tempfile
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from virthouse.api.access import bearer
from virthouse.vm.errors import VmNotFound
from virthouse.vm.models import VmSpec

router = APIRouter(prefix="/api/v1/cli", tags=["remote CLI"])
Owner = Annotated[str, Depends(bearer)]
MAX_DURATION = 3600
MAX_TRANSFER = 256 * 1024 * 1024


@dataclass
class Job:
    owner: str
    pid: int
    expiry: asyncio.Task


class Jobs:
    def __init__(self, manager):
        self.manager = manager
        self.active: dict[str, Job] = {}

    def add(self, vm, owner):
        async def expire():
            await asyncio.sleep(MAX_DURATION)
            await self.remove(vm.id)

        self.active[vm.id] = Job(owner, vm.pid, asyncio.create_task(expire()))

    def get(self, vm_id, owner):
        job = self.active.get(vm_id)
        if not job or job.owner != owner:
            raise HTTPException(404, "Unknown CLI VM.")
        return job

    async def remove(self, vm_id):
        job = self.active.pop(vm_id, None)
        if not job:
            return
        if job.expiry is not asyncio.current_task():
            job.expiry.cancel()
        try:
            if self.manager.get(vm_id).pid in (None, job.pid):
                await self.manager.delete(vm_id)
        except VmNotFound:
            pass

    async def revoke(self, owner):
        for vm_id, job in list(self.active.items()):
            if job.owner == owner or job.owner.startswith(owner + "/"):
                await self.remove(vm_id)

    async def close(self):
        for vm_id in list(self.active):
            await self.remove(vm_id)


class Launch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_image: str
    cpus: int = Field(ge=1)
    memory_mb: int = Field(ge=1)
    lease: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}\.[0-9a-f]{32}$")


def summary(vm):
    return {"id": vm.id, "name": vm.name, "status": vm.status}


@router.get("/vms")
async def list_vms(request: Request, owner: Owner, inventory: bool = False):
    jobs = request.app.state.jobs
    if inventory:
        store = request.app.state.access
        with store.lock:
            granted = store.db.execute("SELECT 1 FROM vm_list_grants WHERE token_id=?", (owner,)).fetchone()
        if granted:
            return {"all_on_host": True, "vms": [summary(vm) for vm in jobs.manager.list()]}
    # exec and cp use the original list for name resolution, even with a listing grant.
    owned = [summary(vm) for vm in jobs.manager.list()
             if (job := jobs.active.get(vm.id)) and job.owner == owner and vm.pid == job.pid]
    return {"all_on_host": False, "vms": owned} if inventory else owned


@router.get("/images")
async def images(request: Request, owner: Owner):
    return catalog(request.app.state)


def catalog(state):
    return {"images": [i.model_dump(include={"name", "display_name", "file", "status", "default_cpus",
                                              "default_memory_mb"})
                       for i in state.images.images if i.status == "usable"]}


@router.post("/vms", status_code=201)
async def launch(body: Launch, request: Request, owner: Owner):
    state = request.app.state
    if body.lease:
        from virthouse.api.devices import route_lease
        return await route_lease(state, owner, body.lease, "start", spec=body.model_dump(exclude={"lease"}))
    return await start_job(state, owner, body)


async def start_job(state, owner, body, handle=None):
    if not any(i.file == body.base_image and i.status == "usable" for i in state.images.images):
        raise HTTPException(400, "Choose a usable image.")
    if not os.environ.get("VIRTHOUSE_CLI_SOCKET"):
        raise HTTPException(503, "The host CLI socket is disabled.")
    spec = VmSpec(name=f"ci-{owner[-8:]}", **body.model_dump(exclude={"lease"}))
    vm = await state.vms.start(spec, reservation=(owner, handle)) if handle else await state.vms.start(spec)
    state.jobs.add(vm, owner)
    # A token may have been revoked while the host was allocating the VM.
    with state.access.lock:
        valid = state.access.db.execute("SELECT 1 FROM tokens WHERE id=?", (owner,)).fetchone()
    if handle:
        actor = owner.split("/")[0]
        valid = state.devices.granted(actor) and (valid or "/" in owner)
    if not valid:
        await state.jobs.remove(vm.id)
        raise HTTPException(401, "Revoked API token.")
    state.history.record(level="information", action="cli.start", subject_kind="host",
                         subject_name="VirtHouse", message=f"Runner {owner} launched VM {vm.id}.")
    return summary(vm)


@router.delete("/vms/{vm_id}", status_code=204)
async def release(vm_id: str, request: Request, owner: Owner):
    if "." in vm_id:
        from virthouse.api.devices import forward_vm
        await forward_vm(request.app.state, owner, vm_id, "delete")
        return
    jobs = request.app.state.jobs
    jobs.get(vm_id, owner)
    await jobs.remove(vm_id)


async def read_output(stream):
    data = bytearray()
    while block := await stream.read(65536):
        if len(data) + len(block) > MAX_TRANSFER:
            raise HTTPException(413, "Guest output exceeds 256 MiB.")
        data.extend(block)
    return bytes(data)


@router.post("/vms/{vm_id}/worker")
async def worker(vm_id: str, request: Request, owner: Owner, wait: int = 15):
    if "." in vm_id:
        from virthouse.api.devices import forward_vm
        result = await forward_vm(request.app.state, owner, vm_id, "worker", wait, request.stream())
        return Response(result, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})
    return await run_worker(request.app.state, owner, vm_id, wait, request.stream())


async def run_worker(state, owner, vm_id, wait, chunks):
    jobs = state.jobs
    jobs.get(vm_id, owner)
    # stdin contains the existing guest worker protocol. Never interpret guest argv,
    # file paths or file contents as arguments to a host command.
    with tempfile.TemporaryFile() as payload:
        async for chunk in chunks:
            if payload.tell() + len(chunk) > MAX_TRANSFER:
                raise HTTPException(413, "Upload exceeds 256 MiB.")
            payload.write(chunk)
        payload.seek(0)
        job = jobs.get(vm_id, owner)
        executable = os.getenv("VIRTHOUSE_CLI_BINARY", str(Path.home() / ".local/bin/vh"))
        if not os.access(executable, os.X_OK):
            raise HTTPException(503, "Install the matching vh binary on the host.")
        proc = await asyncio.create_subprocess_exec(
            executable, "relay", vm_id, str(job.pid), str(max(1, min(wait, 600))),
            stdin=payload, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            async with asyncio.timeout(MAX_DURATION):
                stdout, stderr, code = await asyncio.gather(
                    read_output(proc.stdout), read_output(proc.stderr), proc.wait())
        except TimeoutError as exc:
            raise HTTPException(504, "CLI request timed out.") from exc
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()
    # Binary-safe framing: status, stderr length, stderr, stdout.
    return Response(bytes([code if 0 <= code < 256 else 125]) + len(stderr).to_bytes(4, "big")
                    + stderr + stdout, media_type="application/octet-stream",
                    headers={"Cache-Control": "no-store"})
