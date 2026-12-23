"""Load Packer Creating-form templates from config/packer-templates/*.yaml."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from virthouse.config.images import ManagedSSH
from virthouse.config.loader import DEFAULT_CONFIG_PATH

DEFAULT_PACKER_TEMPLATES_DIR = DEFAULT_CONFIG_PATH.parent / "packer-templates"

_DRAFT_KEYS = (
    "name",
    "vm_name",
    "disk_size",
    "machine_type",
    "cpus",
    "memory",
    "firmware",
    "efi_code",
    "efi_vars",
    "boot_wait",
    "boot_command",
    "user_data",
    "meta_data",
    "communicator",
    "username",
    "password",
    "timeout",
    "shutdown_command",
    "shutdown_timeout",
)


class PackerTemplate(BaseModel):
    """One selectable Packer draft template from disk."""

    id: str
    title: str
    iso_match: str = ""
    managed_ssh: ManagedSSH | None = None
    name: str = ""
    vm_name: str = ""
    disk_size: str = "40960M"
    machine_type: str = "q35"
    cpus: str = "2"
    memory: str = "2048"
    firmware: str = "bios"
    efi_code: str = ""
    efi_vars: str = ""
    boot_wait: str = "10s"
    boot_command: str = ""
    user_data: str = ""
    meta_data: str = ""
    communicator: str = "ssh"
    username: str = ""
    password: str = ""
    timeout: str = "5m"
    shutdown_command: str = ""
    shutdown_timeout: str = "5m"
    disk_interface: str = "virtio"
    net_device: str = "virtio-net"
    boot_key_interval: str = ""
    floppy_files: dict[str, str] = Field(default_factory=dict)
    cd_files: dict[str, str] = Field(default_factory=dict)
    provisioners: list[dict] = Field(default_factory=list)

    @field_validator("id", "title")
    @classmethod
    def _required_text(cls, value: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("must not be empty")
        return text

    @field_validator(
        "cpus",
        "memory",
        "disk_size",
        "machine_type",
        "firmware",
        "efi_code",
        "efi_vars",
        "boot_wait",
        "boot_command",
        "user_data",
        "meta_data",
        "communicator",
        "username",
        "password",
        "timeout",
        "shutdown_command",
        "shutdown_timeout",
        "name",
        "vm_name",
        "iso_match",
        "disk_interface",
        "net_device",
        "boot_key_interval",
        mode="before",
    )
    @classmethod
    def _stringify(cls, value: object) -> str:
        if value is None:
            return ""
        return str(value)


    @property
    def is_windows(self) -> bool:
        return "windows" in self.id.lower() or self.communicator == "winrm"


class PackerTemplateError(Exception):
    """Template file could not be loaded or validated."""


def packer_templates_dir(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser().resolve()
    return DEFAULT_PACKER_TEMPLATES_DIR.resolve()


def list_templates(directory: str | Path | None = None) -> list[PackerTemplate]:
    """Return selectable templates from the directory root (not _common/)."""
    root = packer_templates_dir(directory)
    if not root.is_dir():
        return []
    seen: set[Path] = set()
    templates: list[PackerTemplate] = []
    for path in sorted(root.glob("*.yaml")) + sorted(root.glob("*.yml")):
        resolved = path.resolve()
        if path.name.startswith(".") or path.name.startswith("_") or resolved in seen:
            continue
        seen.add(resolved)
        try:
            templates.append(load_template_file(path, root=root))
        except PackerTemplateError:
            continue
    templates.sort(key=lambda item: (item.title.lower(), item.id))
    return templates


def match_template(filename: str, directory: str | Path | None = None) -> PackerTemplate | None:
    """Return the first template whose iso_match fits this ISO file name."""
    return next((t for t in list_templates(directory) if matches_iso(t, filename)), None)


def matches_iso(template: PackerTemplate, filename: str) -> bool:
    """Multiple templates can match the same installer, including duplicates."""
    pattern = template.iso_match.strip()
    if not pattern:
        return False
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error:
        return False
    path = Path(filename)
    return bool(compiled.search(path.stem) or compiled.search(path.name))


def get_template(template_id: str, directory: str | Path | None = None) -> PackerTemplate:
    """Return one template by id, or raise PackerTemplateError."""
    wanted = str(template_id or "").strip()
    if not wanted:
        raise PackerTemplateError("template id is required")
    for item in list_templates(directory):
        if item.id == wanted:
            return item
    raise PackerTemplateError(f"packer template not found: {wanted}")


def load_template_file(
    path: str | Path, root: str | Path | None = None, *,
    draft: str | None = None, dependencies: set[Path] | None = None,
) -> PackerTemplate:
    """Load and validate a single YAML template file, resolving ``include``."""
    file_path = Path(path).expanduser().resolve()
    if draft is None and not file_path.is_file():
        raise PackerTemplateError(f"packer template not found: {file_path}")
    base_root = Path(root).expanduser().resolve() if root is not None else file_path.parent
    # Validate drafts at their real path so an include back to the file is a cycle.
    merged = _load_merged_mapping(file_path, base_root, (), draft=draft, dependencies=dependencies)
    packages = _as_package_list(merged.pop("packages", None))
    merged.pop("include", None)
    payload = {
        key: merged.get(key)
        for key in (
            "id",
            "title",
            "iso_match",
            "managed_ssh",
            *_DRAFT_KEYS,
            "disk_interface",
            "net_device",
            "boot_key_interval",
            "floppy_files",
            "cd_files",
            "provisioners",
        )
    }
    if payload.get("provisioners") is None:
        payload["provisioners"] = []
    if not isinstance(payload["provisioners"], list):
        raise PackerTemplateError(f"provisioners must be a list: {file_path.name}")
    payload["floppy_files"] = _as_file_map(payload.get("floppy_files"), "floppy_files", file_path.name)
    payload["cd_files"] = _as_file_map(payload.get("cd_files"), "cd_files", file_path.name)
    if packages and str(payload.get("user_data") or "").strip():
        payload["user_data"] = _inject_packages(str(payload.get("user_data") or ""), packages)
    try:
        return PackerTemplate.model_validate(payload)
    except Exception as exc:
        raise PackerTemplateError(f"invalid packer template {file_path.name}: {exc}") from exc


def _load_merged_mapping(
    path: Path, root: Path, stack: tuple[Path, ...], *,
    draft: str | None = None, dependencies: set[Path] | None = None,
) -> dict[str, Any]:
    if path in stack:
        cycle = " -> ".join(item.name for item in stack + (path,))
        raise PackerTemplateError(f"packer template include cycle: {cycle}")
    try:
        raw = yaml.safe_load(draft if draft is not None else path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise PackerTemplateError(f"invalid packer template YAML in {path.name}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PackerTemplateError(f"packer template root must be a mapping: {path.name}")

    merged: dict[str, Any] = {}
    includes = raw.get("include") or []
    if isinstance(includes, str):
        includes = [includes]
    if not isinstance(includes, list):
        raise PackerTemplateError(f"include must be a string or list: {path.name}")
    for entry in includes:
        child = _resolve_include(str(entry), path.parent, root)
        if dependencies is not None:
            dependencies.add(child)
        child_data = _load_merged_mapping(child, root, stack + (path,), dependencies=dependencies)
        merged = _merge_template_dicts(merged, child_data)

    own = {key: value for key, value in raw.items() if key != "include"}
    return _merge_template_dicts(merged, own)


def _resolve_include(entry: str, base_dir: Path, root: Path) -> Path:
    text = entry.strip()
    if not text or text.startswith("/") or ".." in Path(text).parts:
        raise PackerTemplateError(f"invalid include path: {entry}")
    candidate = (base_dir / text).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PackerTemplateError(f"include escapes packer-templates dir: {entry}") from exc
    if not candidate.is_file():
        raise PackerTemplateError(f"include not found: {entry}")
    return candidate


def _merge_template_dicts(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in overlay.items():
        if key == "packages":
            result["packages"] = _merge_package_lists(result.get("packages"), value)
            continue
        if key == "provisioners" and isinstance(value, list):
            prior = result.get("provisioners")
            if isinstance(prior, list):
                result["provisioners"] = list(prior) + list(value)
            else:
                result["provisioners"] = list(value)
            continue
        result[key] = value
    return result


def _as_file_map(value: object, label: str, filename: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PackerTemplateError(f"{label} must be a mapping of file name to text: {filename}")
    files: dict[str, str] = {}
    for raw_name, raw_body in value.items():
        name = Path(str(raw_name)).name
        if not name or name in {".", ".."}:
            raise PackerTemplateError(f"{label} has an invalid file name: {filename}")
        files[name] = "" if raw_body is None else str(raw_body)
    return files


def _as_package_list(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PackerTemplateError("packages must be a list of package names")
    packages: list[str] = []
    for item in value:
        name = str(item).strip()
        if name:
            packages.append(name)
    return packages


def _merge_package_lists(left: object, right: object) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for name in _as_package_list(left) + _as_package_list(right):
        if name in seen:
            continue
        seen.add(name)
        merged.append(name)
    return merged


def _inject_packages(user_data: str, packages: list[str]) -> str:
    """Merge top-level packages into cloud-config autoinstall.packages."""
    text = user_data or ""
    had_header = text.lstrip().startswith("#cloud-config")
    try:
        doc = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError as exc:
        raise PackerTemplateError(f"user_data is not valid YAML for package merge: {exc}") from exc
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise PackerTemplateError("user_data must be a YAML mapping to merge packages")
    autoinstall = doc.get("autoinstall")
    if autoinstall is None:
        autoinstall = {}
        doc["autoinstall"] = autoinstall
    if not isinstance(autoinstall, dict):
        raise PackerTemplateError("user_data autoinstall must be a mapping to merge packages")
    existing = autoinstall.get("packages")
    autoinstall["packages"] = _merge_package_lists(existing, packages)
    body = yaml.safe_dump(doc, default_flow_style=False, sort_keys=False)
    if had_header:
        return f"#cloud-config\n{body}"
    return body
