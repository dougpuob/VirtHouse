"""Single-hop device discovery, reservations and delegated disposable jobs."""
from __future__ import annotations

import asyncio
import re
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, FiniteFloat, TypeAdapter

from virthouse.api import device_link, remote
from virthouse.api.access import require_admin
from virthouse.host.devices import MAX_TTL, TTL
from virthouse.host.pairing import endpoint

router = APIRouter()
admin = APIRouter(prefix="/api/v1/devices", dependencies=[Depends(require_admin)])
cli = APIRouter(prefix="/api/v1/cli/devices")


class SharedDevice(BaseModel):
    id: str
    name: str
    model: str
    kind: Literal["PCIe", "USB"]
    state: Literal["available", "blocked", "locked", "occupied"]
    reason: str
    elapsed: FiniteFloat | None
    remaining: FiniteFloat | None
    ttl: int = Field(default=TTL, ge=1, le=MAX_TTL)
    owner: str = ""
    vm: str = ""
    vm_status: str = ""


shared_devices = TypeAdapter(list[SharedDevice])


def routes(state):
    addresses = dict(state.devices.rows("SELECT * FROM device_routes"))
    return [{**p, "address": addresses.get(p["id"], p["address"])} for p in state.peers.rows()]


def authorize(state, owner):
    if not state.devices.granted(owner):
        raise HTTPException(403, "Open SYSTEM → Devices → Device access → Runner tokens and select Allow for this runner.")


async def snapshot(state, admin_view=False):
    devices = state.devices
    hardware = await asyncio.to_thread(devices.scan)
    rows = devices.snapshot(hardware, admin=admin_view)
    if admin_view:
        statuses = {vm.id: vm.status for vm in state.vms.list()}
        for row in rows:
            row["vm_status"] = statuses.get(row["vm"], "")
    return rows


async def aggregate(state, admin_view=False):
    async def fetch(peer):
        result = dict(id=peer["id"], name=peer["name"], devices=[], local=False)
        try:
            items = await device_link.call(state, peer["id"], {"op": "list", "details": admin_view})
            result["devices"] = [d.model_dump() for d in shared_devices.validate_python(items)]
            result["observed"] = time.monotonic()
        except ValueError:
            result["error"] = "Invalid device inventory."
        except HTTPException as exc:
            result["error"] = exc.detail
        return result

    targets = [p for p in routes(state) if p["address"]]
    others = await asyncio.gather(*(fetch(p) for p in targets))
    local = await snapshot(state, admin_view)
    for host in others:
        if "error" in host:
            continue
        delay = time.monotonic() - host.pop("observed")
        for row in host["devices"]:
            if row.get("remaining") is not None:
                row["remaining"] = max(0, row["remaining"] - delay)
            if row.get("elapsed") is not None:
                row["elapsed"] += delay
    return [dict(**state.peers.local.public(), devices=local, local=True), *others]


@admin.get("")
async def inventory(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    state = request.app.state
    hosts = await aggregate(state, True)
    tokens = [dict(r) for r in state.devices.rows("SELECT id,name FROM tokens ORDER BY name")]
    peers = routes(state)
    for actor in tokens + peers:
        actor["allowed"] = state.devices.granted(actor["id"])
    return {"hosts": hosts, "tokens": tokens, "peers": peers}


class DeviceIdentity(BaseModel):
    id: str
    fingerprint: str


class VfioSetup(DeviceIdentity):
    group: str


@admin.post("/vfio")
async def prepare_vfio(body: VfioSetup, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.devices.prepare_vfio(body.id, body.fingerprint, body.group)


class Policy(DeviceIdentity):
    enabled: bool


@admin.put("/policy", status_code=204)
async def configure(body: Policy, request: Request):
    request.app.state.devices.configure(body.id, body.fingerprint, body.enabled)


class Recovery(BaseModel):
    id: str
    vm: str


@admin.post("/recover", status_code=204)
async def recover(body: Recovery, request: Request):
    pool = request.app.state.devices
    if body.id in pool.leases or not pool.rows("SELECT 1 FROM device_busy WHERE device=? AND vm=?", body.id, body.vm):
        raise HTTPException(409, "Recovery record changed.")
    pool.write("DELETE FROM device_busy WHERE device=? AND vm=?", body.id, body.vm)
    pool.audit("recover", f"Administrator confirmed RVM {body.vm} exited for {body.id}.")


class Grant(BaseModel):
    id: str
    enabled: bool


@admin.put("/grant", status_code=204)
async def grant(body: Grant, request: Request):
    state = request.app.state
    if state.peers.find(peer_id=body.id):
        state.devices.grant(body.id, body.enabled)
        if not body.enabled:
            await state.jobs.revoke(body.id)
    elif state.devices.rows("SELECT 1 FROM tokens WHERE id=?", body.id):
        if body.enabled:
            state.devices.grant(body.id, True)
        else:
            await cancel_runner(state, body.id)
            for lease in list(state.devices.leases.values()):
                if lease.owner == body.id and lease.vm:
                    await state.jobs.remove(lease.vm)
    else:
        raise HTTPException(404, "Unknown runner or peer.")


class Address(BaseModel):
    id: str
    address: str = Field(max_length=300)


@admin.put("/route", status_code=204)
async def route(body: Address, request: Request):
    state = request.app.state
    if not state.peers.find(peer_id=body.id):
        raise HTTPException(404, "Pair the host first.")
    try:
        address = endpoint(body.address) if body.address else ""
    except ValueError:
        raise HTTPException(400, "Enter a reachable host or HTTP(S) origin.") from None
    state.devices.write("INSERT OR REPLACE INTO device_routes VALUES (?, ?)", body.id, address)


async def cancel_runner(state, owner):
    if state.devices.granted(owner):
        state.devices.grant(owner, False)
        await asyncio.gather(*(device_link.call(state, p["id"], {"op": "cancel", "runner": owner})
                               for p in routes(state) if p["address"]), return_exceptions=True)


@cli.get("")
async def query(request: Request, response: Response, owner: remote.Owner):
    response.headers["Cache-Control"] = "no-store"
    authorize(request.app.state, owner)
    return {"hosts": await aggregate(request.app.state)}


class Lock(BaseModel):
    host: str = "local"
    device: str = Field(min_length=1, max_length=128)


def target(state, host):
    if host == "local":
        return state.peers.local.id
    matches = [p["id"] for p in [state.peers.local.public(), *routes(state)]
               if host in (p["name"], p["id"]) or (len(host) >= 12 and p["id"].startswith(host))]
    if len(matches) != 1:
        raise HTTPException(400, "Unknown or ambiguous host. Use the host ID from vh device list.")
    return matches[0]


@cli.post("/lock")
async def reserve(body: Lock, request: Request, response: Response, owner: remote.Owner):
    response.headers["Cache-Control"] = "no-store"
    state = request.app.state
    authorize(state, owner)
    host = target(state, body.host)
    if host == state.peers.local.id:
        name = state.devices.rows("SELECT name FROM tokens WHERE id=?", owner)[0]["name"]
        reservation = state.devices.reserve(body.device, owner, name)
    else:
        reservation = await device_link.call(state, host, {
            "op": "lock", "runner": owner, "device": body.device, "include_ttl": True,
        })
        authorize(state, owner)
        # Older targets return only a handle and always reserve for 60 seconds.
        if isinstance(reservation, str):
            reservation = {"handle": reservation, "ttl": TTL}
        if (not isinstance(reservation, dict) or not isinstance(reservation.get("handle"), str)
                or not re.fullmatch("[a-f0-9]{32}", reservation["handle"])
                or type(reservation.get("ttl")) is not int or not 1 <= reservation["ttl"] <= MAX_TTL):
            raise HTTPException(502, "Invalid reservation response.")
    return {"lease": host + "." + reservation["handle"], "ttl": reservation["ttl"]}


class Ticket(BaseModel):
    lease: str = Field(pattern=r"^[a-f0-9]{64}\.[a-f0-9]{32}$")


@cli.post("/images")
async def images(ticket: Ticket, request: Request, owner: remote.Owner):
    return await route_lease(request.app.state, owner, ticket.lease, "images")


@cli.post("/unlock", status_code=204)
async def unlock(ticket: Ticket, request: Request, owner: remote.Owner):
    await route_lease(request.app.state, owner, ticket.lease, "unlock")


async def route_lease(state, owner, lease, op, **data):
    authorize(state, owner)
    host, handle = lease.split(".")
    request = dict(op=op, runner=owner, handle=handle, **data)
    if host == state.peers.local.id:
        return await use(state, owner, request)
    result = await device_link.call(state, host, request)
    if op == "start":
        vm = result["id"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,64}", vm):
            raise HTTPException(502, "Invalid target VM identifier.")
        if not state.devices.granted(owner):
            await device_link.call(state, host, {"op": "delete", "runner": owner, "vm": vm})
            raise HTTPException(403, "Device permission revoked.")
        result["id"] = host + "." + vm
    return result


async def use(state, owner, request):
    pool = state.devices
    lease = pool.lookup(owner, request["handle"])
    if request["op"] == "images":
        return remote.catalog(state)
    if request["op"] == "unlock":
        pool.drop(lease.device.id, "unlocked")
        return {}
    if request["op"] == "start":
        spec = remote.Launch.model_validate(request["spec"])
        try:
            return await remote.start_job(state, owner, spec, lease.handle)
        except BaseException:
            if not lease.vm and pool.leases.get(lease.device.id) is lease:
                pool.drop(lease.device.id, "failed")
            raise
    raise ValueError


async def forward_vm(state, owner, vm_id, op, wait=0, stream=None):
    authorize(state, owner)
    host, vm = vm_id.split(".", 1)
    return await device_link.call(state, host, dict(op=op, runner=owner, vm=vm, wait=wait), stream)


async def dispatch(state, peer, request, stream):
    """A peer may request local resources only, under its own runner namespace."""
    op = request["op"]
    if op == "list":
        rows = await snapshot(state)
        if request.get("details"):
            statuses = {vm.id: vm.status for vm in state.vms.list()}
            for row in rows:
                lease = state.devices.leases.get(row["id"])
                if lease and lease.owner.startswith(peer["id"] + "/"):
                    row.update(owner=lease.label, vm=lease.vm, vm_status=statuses.get(lease.vm, ""))
        return rows
    runner = request["runner"]
    if not re.fullmatch("[a-f0-9]{16}", runner):
        raise ValueError
    owner = peer["id"] + "/" + runner
    if op == "cancel":
        state.devices.cancel_owner(owner)
        await state.jobs.revoke(owner)
        return {}
    if op == "lock":
        reservation = state.devices.reserve(request["device"], owner, peer["name"] + "/" + runner[:8])
        return reservation if request.get("include_ttl") else reservation["handle"]
    if op in ("unlock", "images", "start"):
        return await use(state, owner, request)
    vm = request["vm"]
    state.jobs.get(vm, owner)
    if op == "delete":
        await state.jobs.remove(vm)
        return {}
    if op == "worker":
        result = await remote.run_worker(state, owner, vm, int(request["wait"]), stream)
        return result.body
    raise ValueError


router.include_router(admin)
router.include_router(cli)
