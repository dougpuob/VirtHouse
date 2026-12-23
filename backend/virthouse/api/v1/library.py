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
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from virthouse.api.deps import ConfigDep, trusted_console
from virthouse.build.errors import BuildError
from virthouse.build.plan import cached_digest, iso_checksum, preview_plan
from virthouse.config.images import save_images
from virthouse.build.screen import instrument_hcl
from virthouse.config.packer_templates import (
    PackerTemplateError, get_template, load_template_file, packer_templates_dir,
)

router = APIRouter(prefix="/library", tags=["library"])
KEY_FILE = Path.home() / ".config/virthouse/library.key"
_edit_lock = Lock()


def local_dev_access(request: Request) -> bool:
    return os.getenv("VIRTHOUSE_OPEN_LIBRARY") == "1" and trusted_console(request)


@router.get("/access")
def access(request: Request):
    return {"iso_key_required": not local_dev_access(request)}


def require_key(request: Request) -> None:
    if local_dev_access(request):
        return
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


@router.delete("/isos/{name}", dependencies=[Depends(require_key)])
async def delete_iso(name: str, request: Request, config: ConfigDep):
    path = Path(config.paths.isos).expanduser() / name
    if (Path(name).name != name or not name.endswith('.iso') or name.lower().startswith('virtio-win')
            or path.is_symlink() or not path.is_file()):
        raise HTTPException(404, 'Unknown ISO.')
    if any(run.status == 'running' and run.iso == name for run in request.app.state.builds.list()):
        raise HTTPException(409, 'This ISO is in use by a running build.')
    checksum = path.with_name(name + '.sha256')
    if os.path.lexists(checksum) and (checksum.is_symlink() or not checksum.is_file()):
        raise HTTPException(409, 'Unexpected checksum file. Check the ISO directory.')
    try:
        checksum.unlink(missing_ok=True)
        path.unlink()
    except OSError as exc:
        raise HTTPException(500, f'Could not delete ISO: {exc.strerror}') from exc
    return {'name': name}


RecipeName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,128}\.ya?ml$")]


class NewRecipe(BaseModel):
    name: RecipeName
    text: str = Field(max_length=1024 * 1024)


class Edit(NewRecipe):
    revision: str


class MoveRecipe(BaseModel):
    name: RecipeName
    new_name: RecipeName
    revision: str
    title: str = Field(min_length=1, max_length=128, pattern=r"\S")


def document(path: Path):
    data = path.read_bytes()
    return {"name": path.name, "text": data.decode(), "revision": hashlib.sha256(data).hexdigest()}


def require_template_access(request: Request) -> None:
    if os.getenv("VIRTHOUSE_OPEN_TEMPLATES") != "1":
        require_key(request)


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=128, pattern=r"\S")


def save_title(request: Request, field: str, identity: str, title: str):
    state = request.app.state
    title = title.strip()
    names = dict(getattr(state.images, field))
    if title:
        names[identity] = title
    else:
        names.pop(identity, None)
    catalog = state.images.model_copy(update={field: names})
    save_images(catalog, state.images_path)
    state.images = catalog
    return {"title": title}


@router.put("/isos/{name}/title", dependencies=[Depends(require_key)])
async def rename_iso(name: str, body: Rename, request: Request, config: ConfigDep):
    path = Path(config.paths.isos).expanduser() / name
    if not name.endswith(".iso") or name.startswith("virtio-win") or path.is_symlink() or not path.is_file():
        raise HTTPException(404, "Unknown ISO.")
    digest = cached_digest(path)
    if not digest:
        if os.path.lexists(path.with_name(name + ".sha256")):
            raise HTTPException(409, "Invalid ISO checksum file.")
        try:
            await run_in_threadpool(iso_checksum, path)
        except OSError as exc:
            raise HTTPException(500, "Could not cache ISO checksum.") from exc
        digest = cached_digest(path)
        if not digest:
            raise HTTPException(409, "Missing ISO checksum.")
    return save_title(request, "iso_names", digest.lower(), body.title)


@router.put("/recipes/{template_id}/title", dependencies=[Depends(require_template_access)])
def rename_template(template_id: str, body: Rename, request: Request):
    with _edit_lock:
        try:
            template = get_template(template_id, packer_templates_dir())
        except PackerTemplateError as exc:
            raise HTTPException(404, "Unknown template.") from exc
        return save_title(request, "template_names", template.id, body.title)


def _recipe_files(root: Path):
    for path in sorted(root.glob("*.y*ml")):
        if not path.is_symlink() and path.is_file() and re.fullmatch(r"[a-zA-Z0-9][\w.-]*\.ya?ml", path.name):
            yield path


def _read_recipe(path: Path, dependencies: set[Path] | None = None):
    try:
        return load_template_file(path, root=path.parent, dependencies=dependencies)
    except (PackerTemplateError, ValueError):
        return None  # Keep malformed files available for repair.


def _recipe_info(request: Request, path: Path, template):
    doc = document(path)
    if template:
        alias = request.app.state.images.template_names.get(template.id)
        doc.update(id=template.id, title=alias or template.title, alias=alias)
    return doc


@router.get("/recipes", dependencies=[Depends(require_template_access)])
def recipes(request: Request):
    with _edit_lock:
        return [_recipe_info(request, path, _read_recipe(path)) for path in _recipe_files(packer_templates_dir())]


def _require_revision(path: Path, revision: str):
    if path.is_symlink() or not path.is_file():
        raise HTTPException(404, "Unknown template.")
    if document(path)["revision"] != revision:
        raise HTTPException(409, "File changed on the host. Reload before continuing.")


def _check_references(path: Path):
    for other in _recipe_files(path.parent):
        if other == path:
            continue
        dependencies = set()
        _read_recipe(other, dependencies)
        if path in dependencies:
            raise HTTPException(409, f"{other.name} includes {path.name}. Update its include first.")


def _link_new(source: Path, target: Path):
    try:
        os.link(source, target)
    except FileExistsError:
        raise HTTPException(409, "A file with this name already exists.") from None


@router.put("/recipes/rename", dependencies=[Depends(require_template_access)])
def move_recipe(body: MoveRecipe, request: Request):
    root = packer_templates_dir()
    path, target = root / body.name, root / body.new_name
    with _edit_lock:
        _require_revision(path, body.revision)
        template = _read_recipe(path)
        if path != target:
            _check_references(path)
            _link_new(path, target)
        try:
            # Display names stay in the catalog. Existing build IDs and YAML do not change.
            if template:
                title = body.title.strip()
                alias = "" if title == template.title else title
                if alias != request.app.state.images.template_names.get(template.id, ""):
                    save_title(request, "template_names", template.id, alias)
            if path != target:
                path.unlink()
        except OSError:
            if path != target:
                target.unlink(missing_ok=True)
            raise
        return _recipe_info(request, target, template)


@router.delete("/recipes", dependencies=[Depends(require_template_access)])
def delete_recipe(name: RecipeName, revision: str, request: Request):
    path = packer_templates_dir() / name
    with _edit_lock:
        _require_revision(path, revision)
        _check_references(path)
        template = _read_recipe(path)
        if template:
            if any(run.status == "running" and run.template == template.id for run in request.app.state.builds.list()):
                raise HTTPException(409, "This template is in use by a running build.")
            if template.id in request.app.state.images.template_names:
                save_title(request, "template_names", template.id, "")
        path.unlink()
        return {"name": name}


@router.post("/recipes/preview", dependencies=[Depends(require_template_access)])
def preview_recipe(edit: Edit, config: ConfigDep, request: Request):
    with _edit_lock:
        template = _check_recipe(edit)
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
def validate_recipe(edit: Edit):
    with _edit_lock:
        template = _check_recipe(edit)
        return {**document(packer_templates_dir() / edit.name), "id": template.id}


@router.post("/recipes", dependencies=[Depends(require_template_access)], status_code=201)
def create_recipe(edit: NewRecipe, request: Request):
    return _write_recipe(edit, request)


@router.put("/recipes", dependencies=[Depends(require_template_access)])
def edit_recipe(edit: Edit, request: Request):
    return _write_recipe(edit, request)


def _write_recipe(edit: NewRecipe, request: Request):
    root = packer_templates_dir()
    dest = root / edit.name
    with _edit_lock:
        root.mkdir(parents=True, exist_ok=True)
        template = _check_recipe(edit)
        with tempfile.NamedTemporaryFile(dir=root, prefix=".recipe-", delete=False) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(edit.text.encode())
                tmp.flush()
                os.fsync(tmp.fileno())
                if isinstance(edit, Edit):
                    _require_revision(dest, edit.revision)
                    os.replace(path, dest)
                else:
                    _link_new(path, dest)
            finally:
                path.unlink(missing_ok=True)
        return _recipe_info(request, dest, template)


def _check_recipe(edit: NewRecipe):
    root = packer_templates_dir()
    dest = root / edit.name
    original = None
    if isinstance(edit, Edit):
        _require_revision(dest, edit.revision)
        original = _read_recipe(dest)
    elif os.path.lexists(dest):
        raise HTTPException(409, "A file with this name already exists.")
    try:
        template = load_template_file(dest, root=root, draft=edit.text)
        re.compile(template.iso_match)
    except (PackerTemplateError, re.error, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if original and template.id != original.id:
        raise HTTPException(422, "Keep the original template ID.")
    if not original:
        for path in _recipe_files(root):
            other = _read_recipe(path)
            if other and other.id == template.id:
                raise HTTPException(409, f"Template ID already used by {path.name}.")
    return template
