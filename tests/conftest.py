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
