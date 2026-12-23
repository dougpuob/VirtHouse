"""Start a Packer build and show its display."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response

from virthouse.api.deps import ConfigDep
from virthouse.api.v1.images import ImageError, find_qcow2, publish_build
from virthouse.build.errors import BuildError
from virthouse.build.models import BuildRequest, BuildView
from virthouse.build.plan import plan_from_iso
from virthouse.build.runner import BuildRunner
from virthouse.config.images import DEFAULT_IMAGES_PATH, ImageCatalog, ManagedSSH, remove_build, save_images, upsert_build
from virthouse.vm.vnc import proxy_vnc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/builds", tags=["builds"])


def _runner(request: Request) -> BuildRunner:
    return request.app.state.builds


def _catalog_status_hook(request: Request, template_id: str = "", managed_ssh: ManagedSSH | None = None):
    app = request.app

    def record(name: str, status: str) -> None:
        catalog = upsert_build(app.state.images, name, status, template_id, managed_ssh)
        if status == "done":
            try:
                catalog = _promote_finished(app, name, catalog)
                # #region agent log
                try:
                    with Path("/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-96c5a3.log").open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps({
                            "sessionId": "96c5a3",
                            "hypothesisId": "F",
                            "location": "builds.py:record",
                            "message": "promote ok",
                            "data": {"name": name, "status": status},
                            "timestamp": int(time.time() * 1000),
                        }) + "\n")
                except Exception:
                    pass
                # #endregion
            except Exception as exc:
                logger.info("promote skipped for %s", name, exc_info=True)
                # #region agent log
                try:
                    with Path("/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-96c5a3.log").open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps({
                            "sessionId": "96c5a3",
                            "hypothesisId": "F",
                            "location": "builds.py:record",
                            "message": "promote failed",
                            "data": {"name": name, "error": str(exc)},
                            "timestamp": int(time.time() * 1000),
                        }) + "\n")
                except Exception:
                    pass
                # #endregion
        path = getattr(app.state, "images_path", None) or DEFAULT_IMAGES_PATH
        save_images(catalog, path)
        app.state.images = catalog

    return record


def _promote_finished(app, name: str, catalog: ImageCatalog):
    config = app.state.config
    work_dir = Path(config.paths.work).expanduser().resolve() / name
    source = find_qcow2(work_dir)
    bases = Path(config.paths.bases).expanduser().resolve()
    bases.mkdir(parents=True, exist_ok=True)
    disk_name = f"{name}.qcow2"
    target = (bases / disk_name).resolve()
    if target.parent != bases:
        raise ImageError("promoted file must stay inside the bases directory.")
    return publish_build(source, bases / disk_name, name, catalog, name)


@router.get("", response_model=list[BuildView])
async def list_builds(request: Request) -> list[BuildView]:
    """Packs this process has started, newest first."""
    return _runner(request).list()


@router.post("", response_model=BuildView, status_code=201)
async def start_build(body: BuildRequest, request: Request, config: ConfigDep) -> BuildView:
    """Install from an ISO, or run a raw Packer template. Screenshots follow the display."""
    files = None
    extra_qemuargs = None
    name = body.name
    hcl = body.hcl
    template_id = body.template.strip()
    managed_ssh = None
    if body.iso.strip():
        planned = plan_from_iso(
            body.iso, config, name=body.name or None, template=body.template or None,
            overrides=body.overrides, driver_iso=body.driver_iso, template_revision=body.template_revision,
        )
        name = planned.name
        hcl = planned.hcl
        files = planned.files
        extra_qemuargs = planned.extra_qemuargs
        template_id = planned.template_id
        managed_ssh = planned.managed_ssh
        # #region agent log
        try:
            with Path("/home/dougpuob/workspace/virthouse/virthouse.git/.cursor/debug-96c5a3.log").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "sessionId": "96c5a3",
                    "hypothesisId": "D",
                    "location": "builds.py:start_build",
                    "message": "planned iso install",
                    "data": {
                        "iso": planned.iso,
                        "name": planned.name,
                        "template_id": planned.template_id,
                        "checksum": planned.checksum[:20],
                        "login": planned.login,
                        "file_count": len(planned.files),
                        "extra_qemuargs": planned.extra_qemuargs,
                    },
                    "timestamp": int(time.time() * 1000),
                }) + "\n")
        except Exception:
            pass
        # #endregion
    elif not name.strip() or not hcl.strip():
        raise BuildError("Choose an ISO to install.")
    if any(img.name == name or img.file == f"{name}.qcow2" for img in request.app.state.images.images):
        raise BuildError("Image already exists. Choose a new build name.")
    return await _runner(request).start(
        name=name,
        hcl=hcl,
        work=Path(config.paths.work),
        history=request.app.state.history,
        on_status=_catalog_status_hook(request, template_id, managed_ssh),
        files=files,
        extra_qemuargs=extra_qemuargs,
        iso=body.iso.strip(),
        template=template_id,
        overwrite=body.overwrite,
    )


@router.get("/{build_id}", response_model=BuildView)
async def get_build(build_id: str, request: Request) -> BuildView:
    return _runner(request).get(build_id)


@router.post("/{build_id}/cancel", response_model=BuildView)
async def cancel_build(build_id: str, request: Request) -> BuildView:
    """Stop Packer and the QEMU it started."""
    return await _runner(request).cancel(build_id)


@router.delete("/{build_id}", status_code=204)
async def delete_build(build_id: str, request: Request) -> Response:
    """Remove a finished, failed, or cancelled build record and its scratch files."""
    removed = _runner(request).delete(build_id)
    if removed.status != "done":
        catalog = request.app.state.images
        existing = next((item for item in catalog.builds if item.name == removed.name), None)
        if existing is not None and existing.status != "done":
            updated = remove_build(catalog, removed.name)
            path = getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH
            save_images(updated, path)
            request.app.state.images = updated
    return Response(status_code=204)


@router.websocket("/{build_id}/vnc")
async def build_vnc(websocket: WebSocket, build_id: str) -> None:
    """View-only noVNC connects here. Bytes are forwarded to Packer's QEMU."""
    port = _runner(websocket).live_vnc_port(build_id)
    if port is None:
        await websocket.close(code=1008)
        return
    await proxy_vnc(websocket, "127.0.0.1", port)


@router.get("/{build_id}/screen/{name}")
async def build_screen(build_id: str, name: str, request: Request) -> Response:
    """One PNG from this pack. ``latest.png`` is the current display."""
    path = _runner(request).screen_path(build_id, name)
    if path is None or not path.is_file():
        return JSONResponse(status_code=404, content={"detail": "That screenshot is not on this pack."})
    headers = {"Cache-Control": "no-store"} if name == "latest.png" else {"Cache-Control": "public, max-age=86400"}
    return FileResponse(path, media_type="image/png", headers=headers)
