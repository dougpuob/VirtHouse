"""Render a Packer qemu template. Callers never need to write HCL."""

from __future__ import annotations

import re
from pathlib import Path

from virthouse.build.errors import BuildError
from virthouse.build.screen import hcl_string
from virthouse.config.packer_templates import PackerTemplate


def hcl_body(value: str) -> str:
    """Quote a multi-line HCL string, or an empty HCL string."""
    if not value:
        return '""'
    marker = "EOT" if "EOF" in value else "EOF"
    return f"<<-{marker}\n{value.rstrip()}\n{marker}"


def render_hcl(
    template: PackerTemplate,
    *,
    iso_url: str,
    iso_checksum: str,
    name: str,
    vm_name: str,
    work: Path,
    floppy: list[str] | None = None,
    cd_files: list[str] | None = None,
) -> str:
    """Return the HCL Packer will run for this recipe and ISO."""
    lines = [
        "packer {",
        "  required_plugins {",
        "    qemu = {",
        '      source  = "github.com/hashicorp/qemu"',
        '      version = ">= 1.1.0"',
        "    }",
        "  }",
        "}",
        "",
        'source "qemu" "image" {',
        f"  iso_url           = {hcl_string(iso_url)}",
        f"  iso_checksum      = {hcl_string(iso_checksum)}",
        f"  vm_name           = {hcl_string(vm_name)}",
        '  format            = "qcow2"',
        f'  disk_size         = {hcl_string(template.disk_size.strip() or "40960M")}',
        '  accelerator       = "kvm"',
        f'  machine_type      = {hcl_string(template.machine_type.strip() or "q35")}',
        f"  cpus              = {_int_or_zero(template.cpus)}",
        f"  memory            = {_int_or_zero(template.memory)}",
        f'  disk_interface    = {hcl_string(template.disk_interface.strip() or "virtio")}',
        f'  net_device        = {hcl_string(template.net_device.strip() or "virtio-net")}',
        f"  output_directory  = {hcl_string(str(work / name))}",
        "  headless          = true",
        f'  boot_wait         = {hcl_string(template.boot_wait.strip() or "10s")}',
    ]
    if template.boot_key_interval.strip():
        lines.append(f"  boot_key_interval = {hcl_string(template.boot_key_interval.strip())}")
    command = [line for line in str(template.boot_command or "").splitlines() if line]
    if command:
        lines.append("  boot_command      = [")
        for line in command:
            lines.append(f"    {hcl_string(line)},")
        lines.append("  ]")
    if template.user_data.strip() or template.meta_data.strip():
        lines.append("  http_content = {")
        if template.user_data.strip():
            lines.append(f'    "/user-data" = {hcl_body(template.user_data)}')
        if template.meta_data.strip():
            lines.append(f'    "/meta-data" = {hcl_body(template.meta_data)}')
        lines.append("  }")
    floppy_names = [item for item in (floppy or []) if item]
    if floppy_names:
        lines.append("  floppy_files      = [")
        for item in floppy_names:
            lines.append(f"    {hcl_string(item)},")
        lines.append("  ]")
    cd_names = [item for item in (cd_files or []) if item]
    if cd_names:
        lines.append("  cd_files          = [")
        for item in cd_names:
            lines.append(f"    {hcl_string(item)},")
        lines.append("  ]")
    if template.firmware == "uefi":
        lines.append("  efi_boot          = true")
        if template.efi_code.strip():
            lines.append(f"  efi_firmware_code = {hcl_string(template.efi_code.strip())}")
        if template.efi_vars.strip():
            lines.append(f"  efi_firmware_vars = {hcl_string(template.efi_vars.strip())}")
        lines.append('  cdrom_interface   = "ide"')
    lines.append(f"  communicator      = {hcl_string(template.communicator)}")
    if template.communicator == "ssh":
        lines.append(f"  ssh_username      = {hcl_string(template.username)}")
        if template.password:
            lines.append(f"  ssh_password      = {hcl_string(template.password)}")
        lines.append(f'  ssh_timeout       = {hcl_string(template.timeout.strip() or "5m")}')
    elif template.communicator == "winrm":
        lines.append(f"  winrm_username    = {hcl_string(template.username)}")
        if template.password:
            lines.append(f"  winrm_password    = {hcl_string(template.password)}")
        lines.append(f'  winrm_timeout     = {hcl_string(template.timeout.strip() or "5m")}')
        lines.append("  winrm_use_ssl     = false")
        lines.append("  winrm_insecure    = true")
    if template.shutdown_command.strip():
        lines.append(f"  shutdown_command  = {hcl_string(template.shutdown_command.strip())}")
    lines.append(f'  shutdown_timeout  = {hcl_string(template.shutdown_timeout.strip() or "5m")}')
    lines.append("}")
    lines.append("")
    lines.append("build {")
    lines.append('  sources = ["source.qemu.image"]')
    for item in template.provisioners:
        kind = str(item.get("type") or "")
        stage = item.get('stage')
        if stage and not re.fullmatch(r'[a-zA-Z0-9_-]+', str(stage)):
            raise BuildError('Invalid provisioning stage name')
        if kind == "windows-restart":
            lines.extend(['  provisioner "windows-restart" {', '    restart_timeout = "10m"', '  }'])
            continue
        if kind == "file":
            source = str(item.get("source") or "").strip()
            destination = str(item.get("destination") or "").strip()
            if not source or not destination:
                continue
            lines.extend(
                [
                    '  provisioner "file" {',
                    f"    source      = {hcl_string(source)}",
                    f"    destination = {hcl_string(destination)}",
                    "  }",
                ]
            )
            continue
        script = [line for line in str(item.get("script") or "").splitlines() if line]
        if not script:
            continue
        # Windows guests run provisioners over WinRM; "shell" would run under cmd.exe,
        # so a provisioner marked type: powershell is rendered as a PowerShell step.
        kind_hcl = "powershell" if kind == "powershell" else "shell"
        lines.append(f'  provisioner "{kind_hcl}" {{')
        if kind_hcl == "powershell":
            minutes = int(item.get('minutes', 45))
            lines.append(f'    timeout = "{minutes}m"')
            if stage:
                script = [
                    "$ErrorActionPreference = 'Stop'", "$ProgressPreference = 'SilentlyContinue'",
                    f"$stage = '{stage}'", "Write-Output \"VH_STAGE $stage START\"",
                    'try {', *str(item.get('prelude', '')).splitlines(), *script,
                    '} catch {', '  Write-Output "VH_STAGE $stage FAILED: $_ at $($_.InvocationInfo.PositionMessage)"',
                    '  exit 1', '}', 'Write-Output "VH_STAGE $stage OK"', 'exit 0',
                ]
        lines.append("    inline = [")
        for line in script:
            lines.append(f"      {hcl_string(line)},")
        lines.append("    ]")
        lines.append("  }")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def _int_or_zero(value: str) -> str:
    text = str(value or "").strip()
    return text if text.isdigit() else "0"
