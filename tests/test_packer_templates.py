"""Packer Creating-form templates loaded from config/packer-templates/."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from virthouse.config.loader import load_config
from virthouse.config.packer_templates import (
    DEFAULT_PACKER_TEMPLATES_DIR,
    PackerTemplateError,
    get_template,
    list_templates,
    load_template_file,
)
from admin_app import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_default_templates_dir_is_under_config() -> None:
    assert DEFAULT_PACKER_TEMPLATES_DIR == REPO_ROOT / "config" / "packer-templates"


def test_ubuntu_desktop_template_loads_from_disk() -> None:
    path = DEFAULT_PACKER_TEMPLATES_DIR / "ubuntu-24.04-desktop.yaml"
    template = load_template_file(path)
    assert template.id == "ubuntu-24.04-desktop"
    assert template.title == "Ubuntu 24.04 Desktop"
    assert template.name == "ubuntu2404-q35"
    assert template.vm_name == "ubuntu2404-q35.qcow2"
    assert "autoinstall" in template.user_data
    assert "{{ .HTTPIP }}" in template.boot_command
    assert "nocloud-net" in template.boot_command
    assert template.iso_match.startswith("^ubuntu-24")
    assert "cmake" in template.user_data
    assert "libncurses-dev" in template.user_data
    assert "openssh-server" in template.user_data


@pytest.mark.parametrize('edition', ['desktop', 'server'])
def test_ubuntu_desktop_autologin(edition: str) -> None:
    template = get_template(f'ubuntu-24.04-{edition}')
    install = yaml.safe_load(template.user_data)['autoinstall']
    if edition == 'server':
        assert 'ubuntu-desktop-minimal' in install['packages']
    commands = install['late-commands']
    gdm = next(cmd for cmd in commands if '/etc/gdm3/custom.conf' in cmd)
    assert 'AutomaticLoginEnable=true' in gdm
    assert f"AutomaticLogin={install['identity']['username']}" in gdm
    assert 'curtin in-target -- systemctl set-default graphical.target' in commands


def test_common_fragments_are_not_listed_as_templates() -> None:
    ids = [item.id for item in list_templates()]
    assert "ubuntu-24.04-desktop" in ids
    assert all("packages-apt" not in item.id for item in list_templates())
    assert all("packages-rpm" not in item.id for item in list_templates())


def test_include_merges_apt_packages(tmp_path: Path) -> None:
    common = tmp_path / "_common"
    common.mkdir()
    (common / "packages-apt-dev.yaml").write_text(
        "packages:\n  - curl\n  - git\n",
        encoding="utf-8",
    )
    template = tmp_path / "demo.yaml"
    template.write_text(
        "\n".join(
            [
                "id: demo",
                "title: Demo",
                "include:",
                "  - _common/packages-apt-dev.yaml",
                "name: demo",
                "vm_name: demo.qcow2",
                "user_data: |",
                "  #cloud-config",
                "  autoinstall:",
                "    version: 1",
                "    packages:",
                "      - openssh-server",
            ]
        ),
        encoding="utf-8",
    )
    loaded = load_template_file(template, root=tmp_path)
    assert "openssh-server" in loaded.user_data
    assert "curl" in loaded.user_data
    assert "git" in loaded.user_data


def test_include_rejects_path_escape(tmp_path: Path) -> None:
    template = tmp_path / "demo.yaml"
    template.write_text(
        "\n".join(
            [
                "id: demo",
                "title: Demo",
                "include:",
                "  - ../secret.yaml",
                "name: demo",
                "vm_name: demo.qcow2",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(PackerTemplateError, match="invalid include path|escapes"):
        load_template_file(template, root=tmp_path)


def test_list_templates_includes_ubuntu_desktop() -> None:
    ids = [item.id for item in list_templates()]
    assert "ubuntu-24.04-desktop" in ids
    assert "ubuntu-24.04-server" in ids
    assert "windows-11" in ids


def test_server_2025_answer_and_provisioners() -> None:
    from xml.etree import ElementTree

    server = get_template('windows-server-2025')
    assert server.floppy_files == server.cd_files
    xml = server.floppy_files['Autounattend.xml']
    root = ElementTree.fromstring(xml)
    assert root.findtext('.//{*}MetaData/{*}Key') == '/IMAGE/INDEX'
    assert root.findtext('.//{*}MetaData/{*}Value') == '2'
    assert root.findtext('.//{*}InstallTo/{*}DiskID') == '0'
    assert 'ProductKey' not in xml and 'LabConfig' not in xml
    assert len(root.findall('.//{*}LocalAccount')) == 1
    for tag in ('AutoLogon', 'LocalAccount'):
        assert root.findtext(f'.//{{*}}{tag}/{{*}}Password/{{*}}Value') == server.password
    assert 'Disable-LocalUser Administrator' in xml
    assert server.provisioners == get_template('windows-11-dev').provisioners
    scripts = '\n'.join(step.get('script', '') for step in server.provisioners)
    assert '$os.ProductType' in scripts and "'2k25'" in scripts
    assert 'Empty VirtIO driver manifest' in scripts


def test_get_template_by_id() -> None:
    template = get_template("ubuntu-24.04-desktop")
    assert template.title == "Ubuntu 24.04 Desktop"


def test_get_template_missing_raises() -> None:
    with pytest.raises(PackerTemplateError, match="not found"):
        get_template("no-such-template")


def test_invalid_yaml_is_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "broken.yaml"
    bad.write_text("id: only\n[not: valid", encoding="utf-8")
    with pytest.raises(PackerTemplateError, match="invalid"):
        load_template_file(bad)


def test_list_skips_invalid_files(tmp_path: Path) -> None:
    good = tmp_path / "ok.yaml"
    good.write_text(
        "\n".join(
            [
                "id: ok-template",
                "title: OK",
                "name: ok",
                "vm_name: ok.qcow2",
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "bad.yaml").write_text("::::", encoding="utf-8")
    items = list_templates(tmp_path)
    assert [item.id for item in items] == ["ok-template"]


def test_api_lists_and_fetches_ubuntu_desktop() -> None:
    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    app = create_app(config=cfg)
    with TestClient(app) as client:
        listed = client.get("/api/v1/packer/templates")
        assert listed.status_code == 200
        body = listed.json()
        assert any(item["id"] == "ubuntu-24.04-desktop" for item in body)
        one = client.get("/api/v1/packer/templates/ubuntu-24.04-desktop")
        assert one.status_code == 200
        payload = one.json()
        assert payload["name"] == "ubuntu2404-q35"
        assert "autoinstall" in payload["user_data"]
        assert "{{ .HTTPIP }}" in payload["boot_command"]
        missing = client.get("/api/v1/packer/templates/missing")
        assert missing.status_code == 404


def test_packer_js_no_longer_hardcodes_desktop_preset() -> None:
    text = (REPO_ROOT / "frontend" / "src" / "packer.js").read_text(encoding="utf-8")
    assert "ubuntu2404DesktopDraft" not in text
    assert "UBUNTU2404_DESKTOP" not in text
    assert "applyPackerTemplate" in text
    assert "matchPackerTemplate" in text
