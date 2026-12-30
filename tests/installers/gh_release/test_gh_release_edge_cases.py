import io
import os
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from nanolayer.installers.gh_release.gh_release_installer import GHReleaseInstaller
from nanolayer.installers.gh_release.resolvers.asset_resolver import AssetResolver
from nanolayer.installers.gh_release.resolvers.release_resolver import ReleaseResolver
from nanolayer.installers.gh_release.utils.archive import Archive


def test_archive_rejects_unsupported_format(tmp_path: Path) -> None:
    plain_file = tmp_path / "not-an-archive.bin"
    plain_file.write_bytes(b"plain binary payload")

    assert Archive.is_archive(str(plain_file)) is False
    with pytest.raises(ValueError, match="unsupported archive"):
        Archive(str(plain_file))


def _build_library_tar_gz(version_marker: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel_name, content, mode in (
            (
                "mytool/bin/mytool",
                f"#!/bin/sh\necho {version_marker}\n".encode("utf-8"),
                0o755,
            ),
            (
                "mytool/README.md",
                f"readme {version_marker}\n".encode("utf-8"),
                0o644,
            ),
        ):
            info = tarfile.TarInfo(name=rel_name)
            info.size = len(content)
            info.mode = mode
            tar.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def test_gh_release_force_overwrites_existing_binary_and_lib(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    probe_target = tmp_path / "_symlink_target"
    probe_link = tmp_path / "_symlink_probe"
    probe_target.write_text("ok", encoding="utf-8")
    try:
        os.symlink(probe_target, probe_link)
        probe_link.unlink()
        probe_target.unlink()
    except OSError:
        pytest.skip("Symbolic link privileges are not available in this environment")

    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(
        ReleaseResolver,
        "resolve",
        classmethod(
            lambda cls, asked_version, repo, release_tag_regex=None, use_github_api=False, prerelease=False: "v1.0.0"
        ),
    )
    monkeypatch.setattr(
        AssetResolver,
        "resolve",
        classmethod(
            lambda cls, **kwargs: SimpleNamespace(
                name="mytool-linux-x86_64.tar.gz",
                browser_download_url="https://example.com/mytool-linux-x86_64.tar.gz",
            )
        ),
    )

    bin_dir = tmp_path / "bin"
    lib_dir = tmp_path / "lib"

    payload_v1 = _build_library_tar_gz("v1")
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: payload_v1),
    )

    GHReleaseInstaller.install(
        repo="example/mytool",
        binary_names=["mytool"],
        bin_location=bin_dir,
        lib_location=lib_dir,
    )
    assert "v1" in (bin_dir / "mytool").read_text(encoding="utf-8")

    with pytest.raises(
        GHReleaseInstaller.GHReleaseInstallerError, match="already exists"
    ):
        GHReleaseInstaller.install(
            repo="example/mytool",
            binary_names=["mytool"],
            bin_location=bin_dir,
            lib_location=lib_dir,
            force=False,
        )

    payload_v2 = _build_library_tar_gz("v2")
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: payload_v2),
    )

    GHReleaseInstaller.install(
        repo="example/mytool",
        binary_names=["mytool"],
        bin_location=bin_dir,
        lib_location=lib_dir,
        force=True,
    )
    assert "v2" in (bin_dir / "mytool").read_text(encoding="utf-8")
