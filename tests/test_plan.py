"""Unattended install plans: pick an ISO, get a Packer run."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from virthouse.build.errors import BuildError
from virthouse.build.plan import iso_checksum, list_isos, plan_from_iso, unique_name
from virthouse.build.screen import instrument_hcl
from virthouse.config.loader import load_config
from virthouse.config.packer_templates import get_template, match_template
from admin_app import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_ISO = '26100.32230.260111-0550.lt_release_svc_refresh_SERVER_EVAL_x64FRE_en-us.iso'


def _iso(tmp_path: Path, name: str, body: bytes = b"iso") -> Path:
    folder = tmp_path / "isos"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return path


def _config(tmp_path: Path):
    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    cfg.paths.isos = str(tmp_path / "isos")
    cfg.paths.work = str(tmp_path / "work")
    cfg.paths.bases = str(tmp_path / "bases")
    cfg.paths.history = str(tmp_path / "history.db")
    (tmp_path / "work").mkdir()
    (tmp_path / "bases").mkdir()
    (tmp_path / "isos").mkdir(exist_ok=True)
    return cfg


def test_match_ubuntu_desktop_and_windows_iso_names() -> None:
    assert match_template("ubuntu-24.04-desktop-amd64.iso").id == "ubuntu-24.04-desktop"
    assert match_template("ubuntu-24.04.1-desktop-amd64.iso").id == "ubuntu-24.04-desktop"
    assert match_template("ubuntu-24.04.3-live-server-amd64.iso").id == "ubuntu-24.04-server"
    assert match_template("Win11_24H2_English_x64.iso").id == "windows-11"
    assert match_template("windows_10_business_editions.iso").id == "windows-11"
    assert match_template("virtio-win-0.1.266.iso") is None
    assert match_template("random-disc.iso") is None


def test_server_iso_detection_and_manual_selection(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    for name in (SERVER_ISO, 'Windows Server 2025.iso', 'WinServer2025_EVAL.iso'):
        assert match_template(name).id == 'windows-server-2025'
    for name in ('SERVER_EVAL_x64FRE_en-us.iso', 'Windows_Server_2022.iso', SERVER_ISO.replace('26100', '20348')):
        assert match_template(name) is None
    _iso(tmp_path, SERVER_ISO)
    with pytest.raises(BuildError, match='virtio-win'):
        plan_from_iso(SERVER_ISO, cfg)
    _iso(tmp_path, 'virtio-win.iso')
    plan = plan_from_iso(SERVER_ISO, cfg)
    assert plan.name == 'windows-server-2025-q35'
    hcl = instrument_hcl(plan.hcl, tmp_path / 'packer.qmp', 5900, plan.extra_qemuargs)
    assert hcl.count('[ "-cpu", "host" ]') == 1
    _iso(tmp_path, 'Win11.iso')
    for iso, template in ((SERVER_ISO, 'windows-11'), ('Win11.iso', 'windows-server-2025')):
        with pytest.raises(BuildError, match='compatible ISO'):
            plan_from_iso(iso, cfg, template=template)


@pytest.mark.skipif(not shutil.which('packer'), reason='Packer not installed')
def test_server_packer_syntax(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    _iso(tmp_path, SERVER_ISO)
    _iso(tmp_path, 'virtio-win.iso')
    plan = plan_from_iso(SERVER_ISO, cfg)
    hcl = instrument_hcl(plan.hcl, tmp_path / 'packer.qmp', 5900, plan.extra_qemuargs)
    (tmp_path / 'template.pkr.hcl').write_text(hcl, encoding='utf-8')
    for name, text in plan.files.items():
        (tmp_path / name).write_text(text, encoding='utf-8')
    subprocess.run(['packer', 'validate', '-syntax-only', 'template.pkr.hcl'], cwd=tmp_path,
                   env={**os.environ, 'CHECKPOINT_DISABLE': '1'}, timeout=15, check=True)


def test_list_isos_skips_virtio_win_and_attaches_recipes(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso")
    _iso(tmp_path, "Win11_24H2_English_x64.iso")
    _iso(tmp_path, "virtio-win.iso")
    items = list_isos(tmp_path / "isos")
    names = [item.name for item in items]
    assert "ubuntu-24.04-desktop-amd64.iso" in names
    assert "Win11_24H2_English_x64.iso" in names
    assert "virtio-win.iso" not in names
    ubuntu = next(item for item in items if item.name.startswith("ubuntu"))
    assert ubuntu.recipe_id == "ubuntu-24.04-desktop"
    assert ubuntu.os == "Linux"


def test_iso_checksum_caches_sidecar(tmp_path: Path) -> None:
    path = _iso(tmp_path, "disc.iso", b"hello-iso")
    first = iso_checksum(path)
    assert first.startswith("sha256:")
    sidecar = path.with_name("disc.iso.sha256")
    assert sidecar.is_file()
    sidecar.write_text("deadbeef" * 8 + "\n", encoding="utf-8")
    assert iso_checksum(path) == "sha256:" + ("deadbeef" * 8)


def test_unique_name_skips_occupied_work_dir(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "demo").mkdir(parents=True)
    (work / "demo" / "disk.qcow2").write_bytes(b"x")
    assert unique_name(work, "demo") == "demo-2"


def test_plan_ubuntu_desktop_writes_autoinstall_hcl(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso", b"ubuntu")
    planned = plan_from_iso("ubuntu-24.04-desktop-amd64.iso", _config(tmp_path))
    assert planned.template_id == "ubuntu-24.04-desktop"
    assert planned.name == "ubuntu2404-q35"
    assert "autoinstall" in planned.hcl
    assert "nocloud-net" in planned.hcl
    assert "efi_boot" in planned.hcl
    assert "/user-data" in planned.hcl
    assert 'vm_name           = "ubuntu2404-q35.qcow2"' in planned.hcl
    assert planned.iso == "ubuntu-24.04-desktop-amd64.iso"
    assert planned.checksum.startswith("sha256:")
    assert planned.login == "virthouse"


def test_plan_custom_name_does_not_reuse_template_vm_name(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso", b"ubuntu")
    planned = plan_from_iso("ubuntu-24.04-desktop-amd64.iso", _config(tmp_path), name="ubuntu2404-agent-test")
    assert planned.name == "ubuntu2404-agent-test"
    assert 'vm_name           = "ubuntu2404-agent-test.qcow2"' in planned.hcl
    assert "ubuntu2404-q35.qcow2" not in planned.hcl


def test_plan_windows_requires_virtio_win(tmp_path: Path) -> None:
    _iso(tmp_path, "Win11_24H2_English_x64.iso", b"windows")
    with pytest.raises(BuildError, match="virtio-win"):
        plan_from_iso("Win11_24H2_English_x64.iso", _config(tmp_path))


def test_plan_windows_attaches_virtio_and_autounattend(tmp_path: Path) -> None:
    _iso(tmp_path, "Win11_24H2_English_x64.iso", b"windows")
    _iso(tmp_path, "virtio-win.iso", b"virtio")
    planned = plan_from_iso("Win11_24H2_English_x64.iso", _config(tmp_path))
    assert planned.template_id == "windows-11"
    assert "Autounattend.xml" in planned.files
    assert "BypassTPMCheck" in planned.files["Autounattend.xml"]
    assert "winrm_username" in planned.hcl
    assert "floppy_files" in planned.hcl
    assert planned.extra_qemuargs
    # -cdrom keeps Packer default -drive entries (disk, ISO, UEFI pflash) intact.
    assert planned.extra_qemuargs[0][0] == "-cdrom"
    assert planned.extra_qemuargs[0][1].endswith("virtio-win.iso")
    # Windows -drive overrides must re-list every default drive: SATA target disk,
    # install ISO, and both UEFI pflash units.
    drives = [arg[1] for arg in planned.extra_qemuargs if arg[0] == "-drive"]
    assert any("id=satahd" in d for d in drives)
    assert any("if=pflash,unit=0" in d for d in drives)
    assert any("if=pflash,unit=1" in d for d in drives)
    assert any("cdrom0" in d for d in drives)
    assert ["-device", "ide-hd,drive=satahd,bus=ide.3"] in planned.extra_qemuargs


@pytest.mark.parametrize('template', ['windows-11', 'windows-11-dev', 'windows-server-2025'])
def test_windows_tools_and_wrong_iso_guard(tmp_path: Path, template: str, build_passwords) -> None:
    cfg = _config(tmp_path)
    wrong = _iso(tmp_path, 'ubuntu-24.04-desktop-amd64.iso')
    with pytest.raises(BuildError, match='compatible ISO'):
        plan_from_iso(wrong.name, cfg, template=template)
    assert not wrong.with_suffix('.iso.sha256').exists()
    _iso(tmp_path, 'virtio-win.iso')
    win = _iso(tmp_path, 'renamed.iso' if template == 'windows-server-2025' else 'windows11_x64.iso')
    plan = plan_from_iso(win.name, cfg, template=template)
    assert plan.iso == win.name and plan.template_id == template
    assert 'net_device        = "e1000e"' in plan.hcl
    assert not any('netdev=user.0' in arg for _, arg in plan.extra_qemuargs)
    assert any('org.qemu.guest_agent.0' in arg for _, arg in plan.extra_qemuargs)
    drivers, packages, after = plan.hcl.split('provisioner "windows-restart"')
    before = drivers + packages
    assert 'timeout = "3m"' in drivers and 'WaitForExit' in drivers
    assert '05-winget' in drivers and '07-check-virtio' in packages and '15-verify' in after
    assert '$staged -notcontains $inf.Name' in before
    assert 'pnputil.exe /add-driver $inf.FullName /install' not in before
    for tool in ('virtio-win-gt-x64.msi', 'qemu-ga-x86_64.msi', 'pnputil.exe', 'WinFsp.WinFsp',
                 'Git.Git', 'Python.Python.3.15', 'astral-sh.uv', 'Microsoft.PowerShell', 'Microsoft.OpenSSH.Preview'):
        assert tool in before
    assert 'Get-WindowsDriver' in after and 'QEMU-GA' in after and 'verification.log' in after
    assert 'finalize.ps1' in next(line for line in drivers.splitlines() if 'shutdown_command' in line)
    assert 'Get-NetTCPConnection -State Listen -LocalPort 22' in after
    assert after.index('Set-Complexity 0') < after.index('Set-LocalUser -Name virthouse') < after.index('Set-Complexity $original')
    assert f"ConvertTo-SecureString '{build_passwords['windows_login']}'" in after
    assert 'Remove-ItemProperty -Path $winlogon -Name AutoLogonCount' in after
    for key, value in [('DefaultUserName', 'virthouse'), ('DefaultPassword', build_passwords['windows_login']), ('AutoAdminLogon', '1')]:
        assert f"Set-ItemProperty -Path $winlogon -Name {key} -Value '{value}'" in after


def test_plan_unknown_iso_is_rejected(tmp_path: Path) -> None:
    _iso(tmp_path, "mystery.iso", b"nope")
    with pytest.raises(BuildError, match="Choose the operating system yourself"):
        plan_from_iso("mystery.iso", _config(tmp_path))


def test_plan_explicit_template_overrides_file_name(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso", b"ubuntu")
    planned = plan_from_iso("ubuntu-24.04-desktop-amd64.iso", _config(tmp_path), template="ubuntu-24.04-server")
    assert planned.template_id == "ubuntu-24.04-server"
    assert planned.name == "ubuntu2404-server"


def test_plan_explicit_template_installs_renamed_iso(tmp_path: Path) -> None:
    _iso(tmp_path, "my-custom-disc.iso", b"ubuntu")
    planned = plan_from_iso("my-custom-disc.iso", _config(tmp_path), template="ubuntu-24.04-desktop")
    assert planned.template_id == "ubuntu-24.04-desktop"
    assert "autoinstall" in planned.hcl


def test_plan_unknown_template_is_rejected(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso", b"ubuntu")
    with pytest.raises(BuildError, match="Unknown operating system: nope"):
        plan_from_iso("ubuntu-24.04-desktop-amd64.iso", _config(tmp_path), template="nope")


def test_plan_explicit_windows_template_still_needs_virtio_win(tmp_path: Path) -> None:
    _iso(tmp_path, "my-custom-disc.iso", b"windows")
    cfg = _config(tmp_path)
    with pytest.raises(BuildError, match="virtio-win.iso"):
        plan_from_iso("my-custom-disc.iso", cfg, template="windows-11")
    _iso(tmp_path, "virtio-win.iso", b"virtio")
    planned = plan_from_iso("my-custom-disc.iso", cfg, template="windows-11")
    assert planned.template_id == "windows-11"
    assert planned.extra_qemuargs


def test_os_options_report_windows_driver_status(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    _iso(tmp_path, SERVER_ISO)
    app = create_app(config=cfg)
    with TestClient(app) as client:
        options = {item["id"]: item for item in client.get("/api/v1/isos/os-options").json()}
        assert set(options) == {"ubuntu-24.04-desktop", "ubuntu-24.04-server", "windows-11", "windows-11-dev", "windows-server-2025"}
        server = options['windows-server-2025']
        assert server['os'] != options['windows-11']['os']
        assert server['needs_virtio_win'] and not server['virtio_win_available']
        assert client.get('/api/v1/isos').json()[0]['recipe_id'] == server['id']
        assert options["windows-11-dev"]["needs_virtio_win"] is True
        assert options["windows-11"]["needs_virtio_win"] is True
        assert options["windows-11"]["virtio_win_available"] is False
        assert options["ubuntu-24.04-desktop"]["needs_virtio_win"] is False
    _iso(tmp_path, "virtio-win.iso", b"virtio")
    with TestClient(app) as client:
        options = {item["id"]: item for item in client.get("/api/v1/isos/os-options").json()}
        assert options["windows-11"]["virtio_win_available"] is True
        assert options['windows-server-2025']['virtio_win_available'] is True


def test_api_starts_with_explicit_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from virthouse.build.runner import BuildRunner

    started: dict = {}

    async def fake_start(self, **kwargs):
        started.update(kwargs)
        from virthouse.build.models import BuildView

        return BuildView(id="abc", name=kwargs["name"], status="running", output_directory="")

    monkeypatch.setattr(BuildRunner, "start", fake_start)
    _iso(tmp_path, "renamed.iso", b"ubuntu")
    app = create_app(config=_config(tmp_path))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/builds",
            json={"iso": "renamed.iso", "template": "ubuntu-24.04-server", "name": ""},
        )
        assert response.status_code == 201, response.text
        assert response.json()["name"] == "ubuntu2404-server"
        unknown = client.post("/api/v1/builds", json={"iso": "renamed.iso", "template": "nope"})
        assert unknown.status_code == 400
        assert "Unknown operating system" in unknown.json()["detail"]
    assert 'vm_name           = "ubuntu2404-server.qcow2"' in started["hcl"]


def test_windows_template_loads_autounattend() -> None:
    template = get_template("windows-11")
    assert template.communicator == "winrm"
    assert "Autounattend.xml" in template.floppy_files
    assert template.cd_files["Autounattend.xml"] == template.floppy_files["Autounattend.xml"]
    assert "BypassTPMCheck" in template.floppy_files["Autounattend.xml"]


def test_api_lists_isos_and_starts_from_iso_name(tmp_path: Path) -> None:
    _iso(tmp_path, "ubuntu-24.04-desktop-amd64.iso", b"ubuntu")
    cfg = _config(tmp_path)
    app = create_app(config=cfg)
    with TestClient(app) as client:
        listed = client.get("/api/v1/isos")
        assert listed.status_code == 200
        body = listed.json()
        assert body[0]["name"] == "ubuntu-24.04-desktop-amd64.iso"
        assert body[0]["recipe_id"] == "ubuntu-24.04-desktop"
        missing = client.post("/api/v1/builds", json={})
        assert missing.status_code == 400
