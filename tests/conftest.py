from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_michel_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect ~/.michel to a throwaway tmpdir for every test."""
    home = tmp_path / "michel-home"
    home.mkdir()
    monkeypatch.setenv("MICHEL_HOME", str(home))

    # Clear cached modules that captured MICHEL_HOME at import time.
    import importlib

    from michel import config as cfg

    importlib.reload(cfg)
    from michel import registry

    importlib.reload(registry)
    return home
