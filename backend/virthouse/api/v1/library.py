"""Single-host library operations. Browser downloads never trigger server URL requests."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from virthouse.api.deps import ConfigDep
from virthouse.build.errors import BuildError
from virthouse.build.plan import preview_plan
from virthouse.build.screen import instrument_hcl
from virthouse.config.packer_templates import (
    PackerTemplateError, load_template_file, packer_templates_dir,
)

router = APIRouter(prefix="/library", tags=["library"])
KEY_FILE = Path.home() / ".config/virthouse/library.key"
_edit_lock = Lock()


def require_key(request: Request) -> None:
    supplied = request.headers.get("x-virthouse-key", "")
    expected = KEY_FILE.read_text().strip() if KEY_FILE.is_file() else ""
    if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
        raise HTTPException(403, "Library key required. See ~/.config/virthouse/library.key on the host.")


@router.put("/isos/{name}", dependencies=[Depends(require_key)])
async def upload(name: str, request: Request, config: ConfigDep):
    if not re.fullmatch(r"[\w][\w. +()-]{0,180}\.iso", name, re.I):
        raise HTTPException(422, "Use an ISO filename with letters, numbers, spaces, +, -, _, parentheses or dots.")
    root = Path(config.paths.isos).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    target = root / (name[:-4] + ".iso")
    sidecar = target.with_name(target.name + ".sha256")
    if os.path.lexists(target) or os.path.lexists(sidecar):
        raise HTTPException(409, "An ISO or checksum already exists under this name.")
    digest = hashlib.sha256()
    try:
        with tempfile.NamedTemporaryFile(dir=root, prefix=".incoming-") as tmp:
            async for block in request.stream():
                digest.update(block)
                await run_in_threadpool(tmp.write, block)
            tmp.seek(32769)
            if tmp.read(5) not in (b"CD001", b"BEA01", b"NSR02", b"NSR03"):
                raise HTTPException(422, "Expected ISO 9660 or UDF media.")
            await run_in_threadpool(os.fsync, tmp.fileno())
            os.link(tmp.name, target)
    except FileExistsError:
        raise HTTPException(409, "ISO already exists.") from None
    except OSError as exc:
        raise HTTPException(507, f"Could not store ISO: {exc.strerror}") from exc
    # The file is already complete. A missing checksum can be recomputed at build time.
    try:
        with tempfile.NamedTemporaryFile(dir=root) as tmp:
            tmp.write(("sha256:" + digest.hexdigest() + "\n").encode())
            tmp.flush()
            os.link(tmp.name, sidecar)
    except OSError:
        pass
    return {"name": target.name, "sha256": digest.hexdigest()}


class Edit(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,128}\.ya?ml$")
    text: str = Field(max_length=1024 * 1024)
    revision: str


def document(path: Path):
    data = path.read_bytes()
    return {"name": path.name, "text": data.decode(), "revision": hashlib.sha256(data).hexdigest()}


def require_template_access(request: Request) -> None:
    if os.getenv("VIRTHOUSE_OPEN_TEMPLATES") != "1":
        require_key(request)


@router.get("/recipes", dependencies=[Depends(require_template_access)])
def recipes():
    return [document(p) for p in sorted(packer_templates_dir().iterdir())
            if p.is_file() and not p.is_symlink() and re.fullmatch(r"[a-zA-Z0-9][\w.-]*\.ya?ml", p.name)]


@router.post("/recipes/preview", dependencies=[Depends(require_template_access)])
def preview_recipe(edit: Edit, config: ConfigDep, request: Request):
    template, _ = _check_recipe(edit, save=False)
    try:
        plan = preview_plan(template, config)
        socket = Path(config.paths.work).expanduser() / ".runs/preview/packer.qmp"
        hcl = instrument_hcl(plan.hcl, socket, 5900, plan.extra_qemuargs)
    except (BuildError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    files = dict(plan.files)
    if template.user_data:
        files["http/user-data"] = template.user_data
    if template.meta_data:
        files["http/meta-data"] = template.meta_data
    files["template.pkr.hcl"] = hcl
    try:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "template.pkr.hcl").write_text(hcl, encoding="utf-8")
            check = subprocess.run(
                [request.app.state.builds.packer, "validate", "-syntax-only", "template.pkr.hcl"],
                cwd=directory, capture_output=True, text=True, timeout=10,
                env={**os.environ, "CHECKPOINT_DISABLE": "1"},
            )
        return {"files": files, "valid": check.returncode == 0, "message": (check.stdout + check.stderr).strip()}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"files": files, "valid": None, "message": f"Packer syntax check unavailable: {exc}"}


@router.post("/recipes/validate", dependencies=[Depends(require_template_access)])
@router.put("/recipes", dependencies=[Depends(require_template_access)])
def edit_recipe(edit: Edit, request: Request):
    template, doc = _check_recipe(edit, save=request.method == "PUT")
    return {**doc, "id": template.id}


def _check_recipe(edit: Edit, *, save: bool):
    root = packer_templates_dir()
    dest = root / edit.name
    with _edit_lock:
        if dest.is_symlink() or not dest.is_file():
            raise HTTPException(404, "Unknown template.")
        with tempfile.NamedTemporaryFile(dir=root, prefix=".check-", delete=False) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(edit.text.encode())
                tmp.flush()
                template = load_template_file(path, root=root)
                if template.id != load_template_file(dest, root=root).id:
                    raise HTTPException(422, "Keep the original template ID.")
                re.compile(template.iso_match)
                if save:
                    if document(dest)["revision"] != edit.revision:
                        raise HTTPException(409, "File changed. Reload before saving.")
                    os.fsync(tmp.fileno())
                    os.replace(path, dest)
                return template, document(dest)
            except (PackerTemplateError, re.error, ValueError) as exc:
                raise HTTPException(422, str(exc)) from exc
            finally:
                path.unlink(missing_ok=True)
