import gzip
import io
import os
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from nanolayer.installers.gh_release.gh_release_installer import GHReleaseInstaller
from nanolayer.installers.gh_release.resolvers.asset_resolver import AssetResolver
from nanolayer.installers.gh_release.resolvers.binary_resolver import BinaryResolver
from nanolayer.installers.gh_release.resolvers.release_resolver import ReleaseResolver
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


def _create_tar_gz(archive_path: Path, members: list[tuple[str, bytes, int]]) -> None:
    with tarfile.open(archive_path, "w:gz") as tar:
        for name, content, mode in members:
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            info.mode = mode
            tar.addfile(info, io.BytesIO(content))


def test_binary_resolver_ignores_completion_files_and_prefers_bin_dir(
    tmp_path: Path,
) -> None:
    archive_path = tmp_path / "buf-Linux-x86_64.tar.gz"
    _create_tar_gz(
        archive_path,
        [
            # Completion script has same filename 'buf' (even if marked executable)
            ("buf/etc/bash_completion.d/buf", b"# bash completion\n", 0o755),
            ("buf/share/zsh/site-functions/_buf", b"# zsh completion\n", 0o644),
            ("buf/share/man/man1/buf.1", b"manpage\n", 0o644),
            ("buf/bin/buf", b"#!/bin/sh\necho buf-bin\n", 0o755),
            ("buf/bin/protoc-gen-buf-breaking", b"#!/bin/sh\n", 0o755),
            ("buf/bin/protoc-gen-buf-lint", b"#!/bin/sh\n", 0o755),
        ],
    )

    resolved = BinaryResolver.resolve(
        str(archive_path),
        ["buf", "protoc-gen-buf-breaking", "protoc-gen-buf-lint"],
    )
    assert resolved == [
        "buf/bin/buf",
        "buf/bin/protoc-gen-buf-breaking",
        "buf/bin/protoc-gen-buf-lint",
    ]


def _require_symlinks(tmp_path: Path) -> None:
    probe_target = tmp_path / "_symlink_target"
    probe_link = tmp_path / "_symlink_probe"
    probe_target.write_text("ok", encoding="utf-8")
    try:
        os.symlink(probe_target, probe_link)
        probe_link.unlink()
        probe_target.unlink()
    except OSError:
        pytest.skip("Symbolic link privileges are not available in this environment")


def test_gh_release_defaults_lib_name_to_first_binary_when_multiple_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _require_symlinks(tmp_path)
    archive_bytes_io = io.BytesIO()
    with tarfile.open(fileobj=archive_bytes_io, mode="w:gz") as tar:
        for rel_name in (
            "buf/etc/bash_completion.d/buf",
            "buf/bin/buf",
            "buf/bin/protoc-gen-buf-lint",
        ):
            payload = f"#!/bin/sh\necho {rel_name}\n".encode("utf-8")
            info = tarfile.TarInfo(name=rel_name)
            info.size = len(payload)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(payload))
    archive_bytes = archive_bytes_io.getvalue()

    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(
        ReleaseResolver,
        "resolve",
        classmethod(
            lambda cls, asked_version, repo, release_tag_regex=None, use_github_api=False, prerelease=False: "v1.50.0"
        ),
    )
    monkeypatch.setattr(
        AssetResolver,
        "resolve",
        classmethod(
            lambda cls, **kwargs: SimpleNamespace(
                name="buf-Linux-x86_64.tar.gz",
                browser_download_url="https://example.com/buf-Linux-x86_64.tar.gz",
            )
        ),
    )
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: archive_bytes),
    )

    bin_dir = tmp_path / "bin"
    lib_dir = tmp_path / "lib"

    # Issue #6: lib_name is omitted even though multiple binary_names are passed
    GHReleaseInstaller.install(
        repo="bufbuild/buf",
        binary_names=["buf", "protoc-gen-buf-lint"],
        bin_location=bin_dir,
        lib_location=lib_dir,
    )

    assert (lib_dir / "buf" / "buf" / "bin" / "buf").is_file()
    assert (bin_dir / "buf").resolve() == (
        lib_dir / "buf" / "buf" / "bin" / "buf"
    ).resolve()
    assert (bin_dir / "protoc-gen-buf-lint").resolve() == (
        lib_dir / "buf" / "buf" / "bin" / "protoc-gen-buf-lint"
    ).resolve()


@pytest.mark.parametrize("metadata_flag", ["draft", "prerelease"])
def test_stable_install_rechecks_git_tag_release_metadata(monkeypatch, tmp_path, metadata_flag):
    monkeypatch.setattr("platform.system", lambda: "Linux")

    def fake_latest(cls, repo, release_tag_regex=None, prerelease=False):
        assert release_tag_regex == "^cli-"
        assert not prerelease
        return "cli-v2", "cli-v1"

    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: True))
    monkeypatch.setattr(
        ReleaseResolver, "get_latest_git_version_tag",
        classmethod(lambda cls, *args, **kwargs: fake_latest(cls, *args, **kwargs)[0]),
    )
    monkeypatch.setattr(
        ReleaseResolver, "get_latest_release_tag",
        classmethod(lambda cls, *args, **kwargs: fake_latest(cls, *args, **kwargs)[1]),
    )
    checked_tags = []

    def metadata(cls, repo, tag):
        checked_tags.append(tag)
        if tag == "cli-v2":
            return {metadata_flag: True, "assets": []}
        return {"assets": [{"name": "tool", "browser_download_url": "https://example.com/tool", "size": 9}]}

    desk = LinuxInformationDesk
    monkeypatch.setattr(desk, "get_architecture", classmethod(lambda cls: desk.Architecture.x86_64))
    monkeypatch.setattr(desk, "get_release_id", classmethod(lambda cls, id_like=False: desk.LinuxReleaseID.debian))
    monkeypatch.setattr(AssetResolver, "_get_release_dict", classmethod(metadata))
    monkeypatch.setattr(GHReleaseInstaller, "_get_asset", classmethod(lambda cls, url: b"#!/bin/sh\n"))
    bin_location = tmp_path / "bin"
    GHReleaseInstaller.install(
        "example/multi-product", ["tool"], release_tag_regex="^cli-",
        bin_location=bin_location, lib_location=tmp_path / "lib",
    )
    assert checked_tags == ["cli-v2", "cli-v1"]
    assert (bin_location / "tool").read_bytes() == b"#!/bin/sh\n"


def test_single_compressed_file_cannot_satisfy_multiple_binaries(monkeypatch, tmp_path):
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(ReleaseResolver, "resolve", classmethod(lambda cls, **kw: "v1"))
    monkeypatch.setattr(
        AssetResolver, "resolve", classmethod(lambda cls, **kw: SimpleNamespace(
            name="tool.gz", browser_download_url="https://example.com/tool.gz",
        )),
    )
    monkeypatch.setattr(
        GHReleaseInstaller, "_get_asset", classmethod(lambda cls, url: gzip.compress(b"tool")),
    )
    bin_location = tmp_path / "bin"
    with pytest.raises(GHReleaseInstaller.GHReleaseInstallerError, match=r"'tool\.gz' is not an archive"):
        GHReleaseInstaller.install(
            "example/tool", ["tool", "other"], bin_location=bin_location,
            lib_location=tmp_path / "lib",
        )
    assert list(bin_location.iterdir()) == []


def test_binary_resolver_handles_folder_named_like_binary(tmp_path: Path) -> None:
    archive_path = tmp_path / "btop-x86_64-linux-musl.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tar:
        dir_info = tarfile.TarInfo(name="btop")
        dir_info.type = tarfile.DIRTYPE
        dir_info.mode = 0o755
        tar.addfile(dir_info)

        for name, content, mode in (
            ("btop/README.md", b"docs\n", 0o644),
            ("btop/bin/btop", b"#!/bin/sh\necho btop\n", 0o755),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            info.mode = mode
            tar.addfile(info, io.BytesIO(content))

    assert BinaryResolver.resolve(str(archive_path), ["btop"]) == ["btop/bin/btop"]


def test_gh_release_install_handles_non_tar_gz_and_zip_archives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(
        ReleaseResolver, "resolve", classmethod(lambda cls, **kw: "v1.0.0")
    )

    gz_payload = gzip.compress(b"#!/bin/sh\necho chisel\n")
    monkeypatch.setattr(
        AssetResolver,
        "resolve",
        classmethod(
            lambda cls, **kw: SimpleNamespace(
                name="chisel_1.0.0_linux_amd64.gz",
                browser_download_url="https://example.com/chisel.gz",
            )
        ),
    )
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: gz_payload),
    )

    bin_dir = tmp_path / "bin"
    lib_dir = tmp_path / "lib"
    GHReleaseInstaller.install(
        repo="jpillora/chisel",
        binary_names=["chisel"],
        bin_location=bin_dir,
        lib_location=lib_dir,
    )
    assert (bin_dir / "chisel").read_bytes() == b"#!/bin/sh\necho chisel\n"

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zi = zipfile.ZipInfo("bin/exa")
        zi.external_attr = 0o755 << 16
        zf.writestr(zi, b"#!/bin/sh\necho exa\n")

    monkeypatch.setattr(
        AssetResolver,
        "resolve",
        classmethod(
            lambda cls, **kw: SimpleNamespace(
                name="exa-linux-x86_64-v0.10.1.zip",
                browser_download_url="https://example.com/exa.zip",
            )
        ),
    )
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: zip_buf.getvalue()),
    )

    GHReleaseInstaller.install(
        repo="ogham/exa",
        binary_names=["exa"],
        bin_location=bin_dir,
        lib_location=lib_dir,
    )
    assert (bin_dir / "exa").read_bytes() == b"#!/bin/sh\necho exa\n"
