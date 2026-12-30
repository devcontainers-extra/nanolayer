import bz2
import gzip
import io
import json
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from nanolayer.installers.gh_release.resolvers.binary_resolver import BinaryResolver
from nanolayer.installers.gh_release.utils.compressed_file import get_compressed_file
from nanolayer.utils import version as version_mod
from nanolayer.utils.github import get_github_headers


def test_get_github_headers_token_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    headers_none = get_github_headers()
    assert "Authorization" not in headers_none
    assert headers_none["User-Agent"] == "nanolayer"

    monkeypatch.setenv("GH_TOKEN", "gh-tok-123")
    assert get_github_headers()["Authorization"] == "Bearer gh-tok-123"

    monkeypatch.setenv("GITHUB_TOKEN", "gh-actions-456")
    headers_both = get_github_headers({"Accept": "application/octet-stream"})
    assert headers_both["Authorization"] == "Bearer gh-actions-456"
    assert headers_both["Accept"] == "application/octet-stream"


def test_resolve_own_release_version_tag_match_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(version_mod, "_resolve_package_version", lambda pkg: "0.6.0")

    @contextmanager
    def _urlopen_matching_tag(url: str):
        if url.endswith("/tags"):
            yield io.BytesIO(json.dumps([{"name": "v0.6.0"}]).encode("utf-8"))
        else:
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(version_mod, "github_urlopen", _urlopen_matching_tag)
    assert version_mod.resolve_own_release_version() == "v0.6.0"

    @contextmanager
    def _urlopen_fallback_latest(url: str):
        if url.endswith("/tags"):
            yield io.BytesIO(json.dumps([{"name": "v0.5.0"}]).encode("utf-8"))
        elif url.endswith("/releases/latest"):
            yield io.BytesIO(json.dumps({"tag_name": "v0.5.9"}).encode("utf-8"))
        else:
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(version_mod, "github_urlopen", _urlopen_fallback_latest)
    assert version_mod.resolve_own_release_version() == "v0.5.9"


def test_compressed_file_gz_bz2_and_zip_binary_resolution(tmp_path: Path) -> None:
    gz_path = tmp_path / "chisel.gz"
    with gzip.open(gz_path, "wb") as gz_out:
        gz_out.write(b"#!/bin/sh\necho gz-ok\n")

    comp_gz = get_compressed_file(gz_path)
    assert comp_gz is not None
    with comp_gz:
        assert comp_gz.file_type == "gz"
        assert b"gz-ok" in comp_gz.accessor.read()

    bz2_path = tmp_path / "tool.bz2"
    with bz2.open(bz2_path, "wb") as bz2_out:
        bz2_out.write(b"#!/bin/sh\necho bz2-ok\n")

    comp_bz2 = get_compressed_file(bz2_path)
    assert comp_bz2 is not None
    with comp_bz2:
        assert comp_bz2.file_type == "bz2"
        assert b"bz2-ok" in comp_bz2.accessor.read()

    zip_path = tmp_path / "exa.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        non_exec = zipfile.ZipInfo("docs/exa")
        non_exec.external_attr = 0o644 << 16
        zf.writestr(non_exec, b"readme")

        exec_bin = zipfile.ZipInfo("bin/exa")
        exec_bin.external_attr = 0o755 << 16
        zf.writestr(exec_bin, b"#!/bin/sh\necho exa\n")

    assert BinaryResolver.resolve(str(zip_path), ["exa"]) == ["bin/exa"]
