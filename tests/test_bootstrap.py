from __future__ import annotations

import hashlib
import io
import platform
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest

from michel.bootstrap import install as boot


def _make_tarball(members: dict[str, bytes]) -> bytes:
    """Build an in-memory .tar.gz containing the given name → bytes entries."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, payload in members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(payload)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


def test_verify_sha256_accepts_matching():
    data = b"hello world"
    expected = hashlib.sha256(data).hexdigest()
    boot._verify_sha256(data, expected)  # no raise


def test_verify_sha256_rejects_mismatch():
    data = b"hello world"
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        boot._verify_sha256(data, "0" * 64)


@pytest.mark.skipif(platform.system() != "Darwin", reason="arch detection is macOS-only")
def test_supported_arch_known_values():
    with patch("michel.bootstrap.install.platform.machine", return_value="arm64"):
        assert boot._supported_arch() == "aarch64-apple-darwin"
    with patch("michel.bootstrap.install.platform.machine", return_value="x86_64"):
        assert boot._supported_arch() == "x86_64-apple-darwin"


def test_supported_arch_rejects_non_darwin():
    with (
        patch("michel.bootstrap.install.platform.system", return_value="Linux"),
        pytest.raises(RuntimeError, match="macOS only"),
    ):
        boot._supported_arch()


def test_safe_extract_qdrant_flattens_member(tmp_path: Path, monkeypatch):
    # Nested member path; _safe_extract_qdrant should still extract a flat "qdrant" file.
    tarball = _make_tarball({"qdrant-1.17.1/qdrant": b"#!/bin/sh\necho fake\n"})
    monkeypatch.setattr(boot, "QDRANT_BIN", tmp_path / "bin" / "qdrant")
    (tmp_path / "bin").mkdir()

    boot._safe_extract_qdrant(tarball)

    out = tmp_path / "bin" / "qdrant"
    assert out.exists()
    assert out.read_bytes().startswith(b"#!/bin/sh")


def test_safe_extract_qdrant_rejects_archive_without_qdrant(tmp_path: Path, monkeypatch):
    tarball = _make_tarball({"README": b"no binary here"})
    monkeypatch.setattr(boot, "QDRANT_BIN", tmp_path / "bin" / "qdrant")
    (tmp_path / "bin").mkdir()

    with pytest.raises(RuntimeError, match="No `qdrant` binary"):
        boot._safe_extract_qdrant(tarball)


def test_plist_path_env_includes_homebrew():
    p = boot._plist_path_env()
    assert "/opt/homebrew/bin" in p
    assert "/usr/local/bin" in p
    assert "/usr/bin" in p


def test_checksums_match_known_shape():
    # Regression guard: pinned checksums should exist for both Darwin arches
    # and be 64 hex chars.
    for arch in ("aarch64-apple-darwin", "x86_64-apple-darwin"):
        sha = boot.QDRANT_CHECKSUMS[arch]
        assert len(sha) == 64
        int(sha, 16)  # must be valid hex


def test_missing_checksum_raises(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(boot, "QDRANT_BIN", tmp_path / "bin" / "qdrant")
    (tmp_path / "bin").mkdir()
    # Wipe the pinned checksums so the guard trips.
    monkeypatch.setattr(boot, "QDRANT_CHECKSUMS", {})
    monkeypatch.delenv("MICHEL_QDRANT_SHA256", raising=False)
    with pytest.raises(RuntimeError, match="No pinned SHA-256"):
        boot._download_qdrant()


def test_env_override_checksum(tmp_path: Path, monkeypatch):
    # If MICHEL_QDRANT_SHA256 is set, it takes precedence over the pinned map.
    tarball = _make_tarball({"qdrant": b"fake-binary"})
    expected = hashlib.sha256(tarball).hexdigest()

    monkeypatch.setattr(boot, "QDRANT_BIN", tmp_path / "bin" / "qdrant")
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("MICHEL_QDRANT_SHA256", expected)
    # Wipe the pinned map so we know the override is what's being used.
    monkeypatch.setattr(boot, "QDRANT_CHECKSUMS", {})

    class _FakeResp:
        content = tarball

        def raise_for_status(self):
            pass

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(boot.httpx, "Client", _FakeClient)
    boot._download_qdrant()
    assert (tmp_path / "bin" / "qdrant").exists()


def test_download_aborts_on_checksum_mismatch(tmp_path: Path, monkeypatch):
    tarball = _make_tarball({"qdrant": b"genuine"})
    monkeypatch.setattr(boot, "QDRANT_BIN", tmp_path / "bin" / "qdrant")
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("MICHEL_QDRANT_SHA256", "0" * 64)  # deliberately wrong

    class _FakeResp:
        content = tarball

        def raise_for_status(self):
            pass

    class _FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(boot.httpx, "Client", _FakeClient)
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        boot._download_qdrant()
    # And crucially, nothing was written to disk.
    assert not (tmp_path / "bin" / "qdrant").exists()


def test_write_qdrant_config_uses_atomic_write(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(boot, "QDRANT_DIR", tmp_path / "qdrant")
    monkeypatch.setattr(boot, "QDRANT_STORAGE", tmp_path / "qdrant" / "storage")
    (tmp_path / "qdrant").mkdir()

    cfg_path = boot._write_qdrant_config()
    assert cfg_path.exists()
    content = cfg_path.read_text()
    assert "storage_path:" in content
    assert "telemetry_disabled: true" in content
    # No leftover tmp files
    assert not any(p.name.startswith(".") and "michel-tmp" in p.name for p in cfg_path.parent.iterdir())


def test_daemon_entrypoint_errors_when_missing(monkeypatch):
    monkeypatch.setattr(boot.shutil, "which", lambda name: None)
    monkeypatch.setattr(boot.sys, "executable", "/nonexistent/bin/python")
    with pytest.raises(RuntimeError, match="michel-daemon"):
        boot._daemon_entrypoint()
