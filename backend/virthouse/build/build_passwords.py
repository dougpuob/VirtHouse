"""Bind local lab credentials only when preparing an ISO installation."""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from virthouse.build.errors import BuildError
from virthouse.config.packer_templates import PackerTemplate

PASSWORD_FILE = Path.home() / ".config/virthouse/build-passwords.json"
_MARKER = re.compile(r"__VH_(WINDOWS_SETUP|SERVER_SETUP|SERVER_ADMINISTRATOR|WINDOWS_LOGIN|UBUNTU_LOGIN|UBUNTU_HASH)__")


def bind_build_passwords(template: PackerTemplate) -> PackerTemplate:
    """Keep passwords out of shared templates, previews and template revisions."""
    if not _MARKER.fullmatch(template.password):
        return template
    try:
        with PASSWORD_FILE.open(encoding="utf-8") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise BuildError(f"Use a private file owned by the service account (chmod 600): {PASSWORD_FILE}")
            settings = json.load(handle)
    except (OSError, ValueError):
        raise BuildError(f"Configure build passwords in {PASSWORD_FILE}") from None

    def substitute(match: re.Match[str]) -> str:
        key = match[1].lower()
        value = settings.get(key) if isinstance(settings, dict) else None
        # These values appear in XML, HCL, net user and single-quoted PowerShell.
        pattern = r"\$6\$[a-zA-Z0-9=.$/]+" if key == "ubuntu_hash" else r"[A-Za-z0-9!_@.+-]+"
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise BuildError(f"Missing or unsupported {key} in {PASSWORD_FILE}")
        return value

    def replace(text: str) -> str:
        return _MARKER.sub(substitute, text)

    return template.model_copy(update={
        "password": replace(template.password),
        "user_data": replace(template.user_data),
        "shutdown_command": replace(template.shutdown_command),
        "floppy_files": {name: replace(text) for name, text in template.floppy_files.items()},
        "cd_files": {name: replace(text) for name, text in template.cd_files.items()},
        "provisioners": [
            {**step, "script": replace(step["script"])} if isinstance(step.get("script"), str) else step
            for step in template.provisioners
        ],
    })
