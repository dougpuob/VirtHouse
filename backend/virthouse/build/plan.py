"""Turn an ISO file name into a Packer run. That is the Builder interface."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from virthouse.build.errors import BuildError
from virthouse.build.hcl import render_hcl
from virthouse.build.models import InstallOverrides
from virthouse.build.noprompt import noprompt_iso
from virthouse.build.screen import safe_name
from virthouse.build.build_passwords import bind_build_passwords
from virthouse.config.images import ManagedSSH
from virthouse.config.models import SystemConfig
from virthouse.config.packer_templates import (
    PackerTemplate,
    PackerTemplateError,
    get_template,
    list_templates,
    match_template,
    matches_iso,
)

OVMF_CODE = (
    "/usr/share/OVMF/OVMF_CODE_4M.fd",
    "/usr/share/OVMF/OVMF_CODE.fd",
)
OVMF_VARS = (
    "/usr/share/OVMF/OVMF_VARS_4M.fd",
    "/usr/share/OVMF/OVMF_VARS.fd",
)
VIRTIO_WIN_HINT = (
    "Installing Windows needs the virtio-win driver disc (virtio-win.iso) in the ISO directory, "
    "so Windows can see its disk during setup. "
    "Download virtio-win.iso from https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/ "
    "and copy it into the ISO directory, then start the install again."
)


@dataclass
class IsoItem:
    """One install disc on this host, with the recipe it will use if any."""

    name: str
    bytes: int
    title: str
    os: str
    recipe_id: str | None = None
    recipe_title: str | None = None
    recipe_ids: list[str] = field(default_factory=list)
    sha256: str = ""
    login: str = ""


@dataclass
class OsOption:
    """One operating system the user can install, and what it needs on this host."""

    id: str
    title: str
    os: str
    default_name: str
    needs_virtio_win: bool = False
    virtio_win_available: bool = True
    driver_isos: list[str] = field(default_factory=list)
    defaults: dict[str, str] = field(default_factory=dict)
    revision: str = ""


@dataclass
class PlannedBuild:
    """Everything Packer needs for one unattended install."""

    name: str
    template_id: str
    title: str
    iso: str
    checksum: str
    hcl: str
    managed_ssh: ManagedSSH | None = None
    files: dict[str, str] = field(default_factory=dict)
    extra_qemuargs: list[list[str]] = field(default_factory=list)
    login: str = ""


def cached_digest(path: Path) -> str:
    sidecar = path.with_name(path.name + ".sha256")
    try:
        with sidecar.open("rb") as stream:
            value = stream.read(72).decode("ascii").strip().removeprefix("sha256:")
    except (OSError, UnicodeError):
        return ""
    return value if re.fullmatch(r"[a-fA-F0-9]{64}", value) else ""


def list_isos(isos_dir: str | Path) -> list[IsoItem]:
    """Return *.iso files in the ISO directory, newest name first by title."""
    root = Path(isos_dir).expanduser()
    if not root.is_dir():
        return []
    templates = list_templates()
    items: list[IsoItem] = []
    for path in sorted(root.glob("*.iso")):
        if not path.is_file() or path.name.startswith("virtio-win"):
            continue
        matches = [t for t in templates if matches_iso(t, path.name)]
        template = matches[0] if matches else None
        items.append(
            IsoItem(
                name=path.name,
                bytes=path.stat().st_size,
                sha256=cached_digest(path),
                title=_title(path.name, template),
                os=_os_kind(path.name, template),
                recipe_id=template.id if template else None,
                recipe_ids=[t.id for t in matches],
                recipe_title=template.title if template else None,
                login=template.username if template else "",
            )
        )
    items.sort(key=lambda item: item.title.lower())
    return items


def _template_revision(template: PackerTemplate) -> str:
    # Include inherited settings so a shared file change also invalidates a review.
    return hashlib.sha256(template.model_dump_json().encode()).hexdigest()


def _install_defaults(template: PackerTemplate) -> dict[str, str]:
    values = {key: getattr(template, key) for key in InstallOverrides.model_fields}
    fallbacks = {
        "disk_size": "40960M", "machine_type": "q35", "firmware": "bios",
        "disk_interface": "virtio", "net_device": "virtio-net", "boot_wait": "10s",
        "timeout": "5m", "shutdown_timeout": "5m",
    }
    for key, fallback in fallbacks.items():
        values[key] = values[key] or fallback
    if template.is_windows:
        values["disk_interface"] = "sata"  # Explicit QEMU drive in _render_plan.
    return values


def list_os_options(isos_dir: str | Path) -> list[OsOption]:
    """Return the operating systems the Builder offers, with Windows driver status."""
    drivers = list(_driver_discs(Path(isos_dir).expanduser()))
    options: list[OsOption] = []
    for template in list_templates():
        windows = _is_windows(template)
        options.append(
            OsOption(
                id=template.id,
                title=template.title,
                os=_os_kind("", template),
                default_name=template.name or template.id,
                needs_virtio_win=windows,
                virtio_win_available=bool(drivers) or not windows,
                driver_isos=drivers if windows else [],
                defaults=_install_defaults(template),
                revision=_template_revision(template),
            )
        )
    return options


def plan_from_iso(
    iso: str,
    config: SystemConfig,
    name: str | None = None,
    template: str | None = None,
    *,
    overrides: InstallOverrides | None = None,
    driver_iso: str = "",
    template_revision: str = "",
) -> PlannedBuild:
    """Build the Packer template, checksum, and extra files for this ISO.

    An explicit template (a template id) is the operating system the user picked.
    When it is empty, the operating system is detected from the ISO file name.
    """
    iso_name = Path(str(iso or "").strip()).name
    if not iso_name or iso_name in {".", ".."} or not iso_name.lower().endswith(".iso"):
        raise BuildError("Choose an ISO file from the ISO directory.")
    isos = Path(config.paths.isos).expanduser().resolve()
    iso_path = (isos / iso_name).resolve()
    if iso_path.parent != isos or not iso_path.is_file():
        raise BuildError(f"ISO not found in the ISO directory: {iso_name}")
    chosen = str(template or "").strip()
    if chosen:
        try:
            selected = get_template(chosen)
        except PackerTemplateError:
            supported = ", ".join(item.title for item in list_templates()) or "none"
            raise BuildError(f"Unknown operating system: {chosen}. Available: {supported}.") from None
    else:
        selected = match_template(iso_name)
        if selected is None:
            supported = ", ".join(item.title for item in list_templates()) or "none"
            raise BuildError(
                f"Could not tell which operating system {iso_name} is. "
                f"Choose the operating system yourself. Available: {supported}."
            )
    if chosen:
        detected = match_template(iso_name)
        if detected and _os_kind(iso_name, detected) != _os_kind(iso_name, selected):
            raise BuildError(f"ISO {iso_name} matches {detected.title}, not {selected.title}. Choose a compatible ISO.")
    if template_revision and template_revision != _template_revision(selected):
        raise BuildError("The template changed. Reload Templates and review the settings again.")
    changes = overrides.model_dump(exclude_none=True) if overrides else {}
    if selected.is_windows and changes.keys() & {"disk_interface", "machine_type", "firmware"}:
        raise BuildError("Windows uses the template's machine and firmware with a fixed SATA disk.")
    if driver_iso and not selected.is_windows:
        raise BuildError("A driver ISO can only be selected for Windows.")
    driver = None
    if selected.is_windows:
        drivers = _driver_discs(isos)
        driver = drivers.get(driver_iso) if driver_iso else next(iter(drivers.values()), None)
        if not driver:
            raise BuildError("Selected driver ISO is no longer available." if driver_iso else VIRTIO_WIN_HINT)
    template = _with_firmware(selected.model_copy(update={k: str(v) for k, v in changes.items()}))
    template = bind_build_passwords(template)
    checksum = iso_checksum(iso_path)
    work = Path(config.paths.work).expanduser().resolve()
    boot_iso = iso_path
    boot_checksum = checksum
    if _is_windows(template):
        # Skip the UEFI "Press any key to boot from CD or DVD" race.
        rebuilt = noprompt_iso(iso_path, checksum, work / ".cache")
        if rebuilt is not None:
            boot_iso = rebuilt
            boot_checksum = iso_checksum(rebuilt)
    leaf = unique_name(work, name.strip() if name and name.strip() else template.name or Path(iso_name).stem)
    return _render_plan(template, work, leaf, iso_name, checksum, boot_iso, boot_checksum, driver)


def preview_plan(template: PackerTemplate, config: SystemConfig) -> PlannedBuild:
    """Render a draft without reading, hashing or rebuilding installation media."""
    work = Path(config.paths.work).expanduser().resolve()
    isos = Path(config.paths.isos).expanduser().resolve()
    checksum = "sha256:" + "0" * 64
    return _render_plan(_with_firmware(template), work, safe_name(template.name or template.id),
                        "preview.iso", checksum, isos / "preview.iso", checksum, isos / "virtio-win.iso")


def _render_plan(template: PackerTemplate, work: Path, leaf: str, iso_name: str, checksum: str,
                 boot_iso: Path, boot_checksum: str, virtio: Path | None) -> PlannedBuild:
    extra_qemuargs: list[list[str]] = []
    if _is_windows(template):
        if virtio is None:
            raise BuildError(VIRTIO_WIN_HINT)
        if template.id == "windows-server-2025":
            # Server 2025 WinPE resets after Loading files on QEMU's default CPU.
            extra_qemuargs.append(["-cpu", "host"])
        # Windows 11 24H2 Setup rejects the virtio storage driver when it is loaded
        # automatically (DriverPaths or drvload), so install onto a SATA (AHCI) disk,
        # which Windows supports out of the box. Keep the same controller at runtime.
        # QEMU 11 has no "if=sata", so the disk is attached as if=none + ide-hd.
        # Any -drive in qemuargs replaces all of Packer's -drive arguments (target
        # disk, install ISO, answer CD, UEFI pflash), so list them all here. The
        # answer CD is dropped: Autounattend.xml is also on the floppy, and listing
        # Packer's generated CD path is not possible here.
        # The driver disc uses -cdrom, which does not replace -drive.
        extra_qemuargs.extend(
            [
                ["-cdrom", str(virtio)],
                [
                    "-drive",
                    "file={{ .OutputDir }}/{{ .Name }},if=none,id=satahd,format=qcow2,"
                    "cache=writeback,discard=ignore",
                ],
                ["-device", "ide-hd,drive=satahd,bus=ide.3"],
                ["-chardev", "null,id=qga0"],
                ["-device", "virtio-serial"],
                ["-device", "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0"],
                [
                    "-drive",
                    f"file={boot_iso},if=ide,index=0,id=cdrom0,media=cdrom",
                ],
                ["-drive", "file={{ .OutputDir }}/efivars.fd,if=pflash,unit=1,format=raw"],
                ["-drive", f"file={template.efi_code.strip()},if=pflash,unit=0,format=raw,readonly=on"],
            ]
        )
    vm_name = f"{leaf}.qcow2"
    files = dict(template.floppy_files)
    files.update(template.cd_files)
    hcl = render_hcl(
        template,
        iso_url=str(boot_iso),
        iso_checksum=boot_checksum,
        name=leaf,
        vm_name=vm_name,
        work=work,
        floppy=list(template.floppy_files),
        cd_files=list(template.cd_files),
    )
    return PlannedBuild(
        name=leaf,
        template_id=template.id,
        managed_ssh=template.managed_ssh,
        title=template.title,
        iso=iso_name,
        checksum=checksum,
        hcl=hcl,
        files=files,
        extra_qemuargs=extra_qemuargs,
        login=template.username,
    )


def iso_checksum(path: Path) -> str:
    """Return sha256:… for this ISO, caching it next to the file."""
    sidecar = path.with_name(path.name + ".sha256")
    if sidecar.is_file():
        text = sidecar.read_text(encoding="utf-8").strip().split()[0]
        if text.lower().startswith("sha256:"):
            return f"sha256:{text.split(':', 1)[1].lower()}"
        if re.fullmatch(r"[0-9a-fA-F]{64}", text):
            return f"sha256:{text.lower()}"
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    value = f"sha256:{digest.hexdigest()}"
    sidecar.write_text(value + "\n", encoding="utf-8")
    return value


def unique_name(work: Path, base: str) -> str:
    """Return a work-directory leaf Packer can write into."""
    leaf = safe_name(base)
    if _output_free(work / leaf):
        return leaf
    for index in range(2, 100):
        candidate = f"{leaf}-{index}"
        if _output_free(work / candidate):
            return candidate
    raise BuildError(f"Packer will not write into {work / leaf} because it is not empty.")


def _output_free(path: Path) -> bool:
    return not path.exists() or (path.is_dir() and not any(path.iterdir()))


def _with_firmware(template: PackerTemplate) -> PackerTemplate:
    if template.firmware != "uefi":
        return template
    code = template.efi_code.strip() or _first_file(OVMF_CODE)
    variables = template.efi_vars.strip() or _first_file(OVMF_VARS)
    if not code:
        raise BuildError("UEFI firmware OVMF_CODE was not found on this host.")
    return template.model_copy(update={"efi_code": code, "efi_vars": variables})


def _first_file(candidates: tuple[str, ...]) -> str:
    for item in candidates:
        if Path(item).is_file():
            return item
    return ""


def virtio_win_available(isos_dir: str | Path) -> bool:
    """True when a virtio-win driver disc is available for Windows installs."""
    return bool(_driver_discs(Path(isos_dir).expanduser()))


def _driver_discs(isos_dir: Path) -> dict[str, Path]:
    # Only host-discovered filenames may be selected. Never accept a client path.
    discs = {p.name: p for p in sorted(isos_dir.glob("virtio-win*.iso")) if p.is_file()}
    packaged = Path("/usr/share/virtio-win/virtio-win.iso")
    if packaged.is_file():
        discs.setdefault(packaged.name, packaged)
    return discs


def _title(filename: str, template: PackerTemplate | None) -> str:
    if template is not None:
        return template.title
    return Path(filename).stem


def _is_windows(template: PackerTemplate) -> bool:
    return template.is_windows


def _os_kind(filename: str, template: PackerTemplate | None) -> str:
    if template is not None:
        if template.id == "windows-server-2025":
            return "Windows Server 2025"
        return "Windows" if _is_windows(template) else "Linux"
    if re.search(r"win(?:dows)?", filename, re.I):
        return "Windows"
    return "Linux"
