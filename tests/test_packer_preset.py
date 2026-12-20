"""Apply Packer YAML template fields through packerHcl in the browser module."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from virthouse.config.packer_templates import get_template

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_apply_yaml_template_through_packer_hcl() -> None:
    template = get_template("ubuntu-24.04-desktop")
    payload = json.dumps(template.model_dump())
    script = f"""
import {{ applyPackerTemplate, packerHcl }} from './frontend/src/packer.js';
const template = {payload};
const draft = applyPackerTemplate(template, {{
  iso: 'ubuntu-24.04.1-desktop-amd64.iso',
  iso_checksum: 'sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
}});
const hcl = packerHcl({{ paths: {{ work: '/tmp/work', isos: '/tmp/isos' }} }}, draft);
const checks = [
  hcl.includes('github.com/hashicorp/qemu'),
  hcl.includes('autoinstall'),
  hcl.includes('nocloud-net'),
  hcl.includes('"/user-data"'),
  hcl.includes('output_directory  = "/tmp/work/ubuntu2404-q35"'),
  hcl.includes('vm_name           = "ubuntu2404-q35.qcow2"'),
  hcl.includes('efi_boot          = true'),
];
if (checks.some((ok) => !ok)) {{
  console.error(hcl);
  process.exit(1);
}}
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout
