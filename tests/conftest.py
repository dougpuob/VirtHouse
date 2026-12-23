"""Keep history databases opened by the app inside each test's tmp directory."""

from __future__ import annotations

from pathlib import Path

import pytest

from virthouse.history.store import HistoryStore

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def open_store(_path: Path) -> HistoryStore:
        return HistoryStore(tmp_path / "history.db")

    monkeypatch.setattr("virthouse.main.HistoryStore", open_store)


@pytest.fixture(autouse=True)
def isolated_images_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep Packer/promote catalog writes out of the repo config/images.yaml."""
    path = tmp_path / "images-catalog.yaml"
    path.write_text((REPO_ROOT / "config" / "images.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr("virthouse.api.v1.builds.DEFAULT_IMAGES_PATH", path)
    monkeypatch.setattr("virthouse.api.v1.images.DEFAULT_IMAGES_PATH", path)
    return path


@pytest.fixture(autouse=True)
def build_passwords(tmp_path, monkeypatch):
    """Never use the service account's real passwords in tests."""
    import json
    import secrets
    from virthouse.build import build_passwords

    path = tmp_path / "build-passwords.json"
    values = {key: secrets.token_hex(16) for key in
              ("ubuntu_login", "windows_setup", "windows_login", "server_setup", "server_administrator")}
    values["ubuntu_hash"] = "$6$" + secrets.token_hex(32)
    path.write_text(json.dumps(values), encoding="utf-8")
    path.chmod(0o600)
    monkeypatch.setattr(build_passwords, "PASSWORD_FILE", path)
    return values
