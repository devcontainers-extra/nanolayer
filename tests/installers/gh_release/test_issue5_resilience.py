import io
import os
import tarfile
import urllib.error
from http.client import HTTPMessage
from pathlib import Path
from typing import Any

import pytest

from nanolayer.installers.gh_release.gh_release_installer import GHReleaseInstaller
from nanolayer.installers.gh_release.resolvers.asset_resolver import AssetResolver
from nanolayer.installers.gh_release.resolvers.release_resolver import ReleaseResolver
from nanolayer.utils.linux_information_desk import LinuxInformationDesk


def _make_assets(names: list[str]) -> list[AssetResolver.ReleaseAsset]:
    return [
        AssetResolver.ReleaseAsset(
            name=name,
            browser_download_url=f"https://example.invalid/{name}",
            size=1024,
        )
        for name in names
    ]


def _mock_linux_target(
    monkeypatch: pytest.MonkeyPatch,
    *,
    arch: LinuxInformationDesk.Architecture = LinuxInformationDesk.Architecture.x86_64,
    bitness: LinuxInformationDesk.Bitness = LinuxInformationDesk.Bitness.B64BIT,
    distro: LinuxInformationDesk.LinuxReleaseID = LinuxInformationDesk.LinuxReleaseID.debian,
    abi: str = "glibc",
) -> None:
    monkeypatch.setattr(LinuxInformationDesk, "get_architecture", classmethod(lambda cls: arch))
    monkeypatch.setattr(LinuxInformationDesk, "get_bitness", classmethod(lambda cls: bitness))
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_release_id",
        classmethod(lambda cls, id_like=False: distro),
    )
    monkeypatch.setattr(AssetResolver, "_target_abi", staticmethod(lambda d, dl: abi))


def test_bare_x86_fallback_when_no_explicit_x86_64_asset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_linux_target(monkeypatch)
    assets = _make_assets(
        [
            "opengrep_manylinux_x86",
            "opengrep_manylinux_aarch64",
            "opengrep_osx_x86",
            "opengrep_osx_arm64",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("opengrep/opengrep", "v1.0.0", ["opengrep"])
    assert resolved.name == "opengrep_manylinux_x86"


def test_bare_x86_rejected_when_explicit_x86_64_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_linux_target(monkeypatch)
    assets = _make_assets(
        [
            "tool_linux_x86.tar.gz",
            "tool_linux_x86_64.tar.gz",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("org/tool", "v1.0.0", ["tool"])
    assert resolved.name == "tool_linux_x86_64.tar.gz"

    with pytest.raises(
        AssetResolver.AssetResolverError, match="incompatible architecture"
    ):
        AssetResolver.resolve(
            "org/tool",
            "v1.0.0",
            ["tool"],
            asset_regex=r"^tool_linux_x86\.tar\.gz$",
        )


def test_bare_x86_fallback_ignores_foreign_platform_x86_64(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_linux_target(monkeypatch)
    assets = _make_assets(
        [
            "opengrep_manylinux_x86",
            "opengrep_manylinux_aarch64",
            "opengrep_osx_x86_64",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("opengrep/opengrep", "v1.0.0", ["opengrep"])
    assert resolved.name == "opengrep_manylinux_x86"


def test_compact_platform_arch_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_linux_target(monkeypatch)
    assets = _make_assets(
        [
            "akamai-v2.0.0-linuxamd64",
            "akamai-v2.0.0-linuxarm64",
            "akamai-v2.0.0-darwinamd64",
            "akamai-v2.0.0-windowsamd64.exe",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("akamai/cli", "v2.0.0", ["akamai"])
    assert resolved.name == "akamai-v2.0.0-linuxamd64"


@pytest.mark.parametrize(
    ("distro", "abi", "expected"),
    [
        (
            LinuxInformationDesk.LinuxReleaseID.debian,
            "glibc",
            "hydra_2.2.0-linux_64bit.tar.gz",
        ),
        (
            LinuxInformationDesk.LinuxReleaseID.alpine,
            "musl",
            "hydra_2.2.0-linux_sqlite_libmusl_64bit.tar.gz",
        ),
    ],
)
def test_ory_multi_variant_libc_and_build_flavor_resolution(
    monkeypatch: pytest.MonkeyPatch,
    distro: LinuxInformationDesk.LinuxReleaseID,
    abi: str,
    expected: str,
) -> None:
    _mock_linux_target(monkeypatch, distro=distro, abi=abi)
    assets = _make_assets(
        [
            "hydra_2.2.0-linux_64bit.tar.gz",
            "hydra_2.2.0-linux_sqlite_64bit.tar.gz",
            "hydra_2.2.0-linux_sqlite_libmusl_64bit.tar.gz",
            "hydra_2.2.0-linux_arm64.tar.gz",
            "hydra_2.2.0-macos_64bit.tar.gz",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("ory/hydra", "v2.2.0", ["hydra"])
    assert resolved.name == expected


@pytest.mark.parametrize(
    ("distro", "abi", "expected"),
    [
        (LinuxInformationDesk.LinuxReleaseID.debian, "glibc", "opa_linux_amd64"),
        (LinuxInformationDesk.LinuxReleaseID.alpine, "musl", "opa_linux_amd64_static"),
    ],
)
def test_static_vs_dynamic_tie_breaking(
    monkeypatch: pytest.MonkeyPatch,
    distro: LinuxInformationDesk.LinuxReleaseID,
    abi: str,
    expected: str,
) -> None:
    _mock_linux_target(monkeypatch, distro=distro, abi=abi)
    assets = _make_assets(
        [
            "opa_linux_amd64",
            "opa_linux_amd64_static",
            "opa_linux_arm64_static",
            "opa_darwin_amd64",
        ]
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(lambda cls, repo, ver, stable_only=False: assets),
    )

    resolved = AssetResolver.resolve("open-policy-agent/opa", "v1.0.0", ["opa"])
    assert resolved.name == expected


def test_numeric_semver_sorting_and_prerelease_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(
            lambda cls, repo, regex=None: ["v1.0.2", "v1.0.9", "v1.0.10", "v1.0.1"]
        ),
    )
    assert ReleaseResolver.get_latest_git_version_tag("org/repo") == "v1.0.10"

    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(
            lambda cls, repo, regex=None: ["v1.0.0-rc.2", "v1.0.0-rc.10", "v1.0.0"]
        ),
    )
    assert (
        ReleaseResolver.get_latest_git_version_tag("org/repo", prerelease=True)
        == "v1.0.0"
    )

    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, regex=None: ["v1.0.0-rc.2", "v1.0.0-rc.10"]),
    )
    assert (
        ReleaseResolver.get_latest_git_version_tag("org/repo", prerelease=True)
        == "v1.0.0-rc.10"
    )

    # Regression guard: major version must not be swallowed by prefix matching.
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, regex=None: ["v0.9.0", "v1.0.0", "v0.19.5"]),
    )
    assert ReleaseResolver.get_latest_git_version_tag("org/repo") == "v1.0.0"

    # Multi-part (4-segment) versions and attached alpha prefixes sort numerically.
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(
            lambda cls, repo, regex=None: ["v1.2.3", "v1.2.3.4", "v1.2.3.10"]
        ),
    )
    assert ReleaseResolver.get_latest_git_version_tag("org/repo") == "v1.2.3.10"

    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, regex=None: ["go1.23.4", "go2.0.0", "go1.9.0"]),
    )
    assert ReleaseResolver.get_latest_git_version_tag("org/repo") == "go2.0.0"

    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: True))
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(lambda cls, repo, regex=None: ["0.15.13"]),
    )
    assert ReleaseResolver.resolve("v0.15.13", "astral-sh/ruff") == "0.15.13"


def test_release_resolver_clear_404_diagnostic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nanolayer.installers.gh_release.resolvers import release_resolver as rr_mod

    def _raise_404(url: str, **_kwargs: Any) -> Any:
        raise urllib.error.HTTPError(
            url, 404, "Not Found", HTTPMessage(), io.BytesIO(b"")
        )

    monkeypatch.setattr(rr_mod, "github_urlopen", _raise_404)

    with pytest.raises(
        ReleaseResolver.ReleaseResolverError,
        match=r"HTTP 404.*org/archived-or-missing",
    ):
        ReleaseResolver.get_latest_release_tag("org/archived-or-missing")

    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: True))
    monkeypatch.setattr(
        rr_mod.subprocess,
        "run",
        lambda args, **_kw: rr_mod.subprocess.CompletedProcess(
            args, 128, stdout="", stderr="remote: Repository not found.\n"
        ),
    )
    with pytest.raises(
        ReleaseResolver.ReleaseResolverError,
        match=r"HTTP 404.*org/archived-or-missing",
    ):
        ReleaseResolver.resolve("latest", "org/archived-or-missing")


def test_gh_release_installer_unlinks_temp_archive_before_copytree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    archive_bytes = io.BytesIO()
    with tarfile.open(fileobj=archive_bytes, mode="w:gz") as tf:
        for name, content, mode in (
            ("bin/mytool", b"#!/bin/sh\necho hi\n", 0o755),
            ("share/README.txt", b"docs\n", 0o644),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            info.mode = mode
            tf.addfile(info, io.BytesIO(content))
    payload = archive_bytes.getvalue()

    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr(
        ReleaseResolver,
        "resolve",
        classmethod(lambda cls, **kwargs: "v1.0.0"),
    )
    monkeypatch.setattr(
        AssetResolver,
        "resolve",
        classmethod(
            lambda cls, **kwargs: AssetResolver.ReleaseAsset(
                name="mytool.tar.gz",
                browser_download_url="https://example.invalid/mytool.tar.gz",
                size=len(payload),
            )
        ),
    )
    monkeypatch.setattr(
        GHReleaseInstaller,
        "_get_asset",
        classmethod(lambda cls, url, headers=None: payload),
    )

    archive_existed_during_copytree: list[bool] = []
    import shutil

    orig_copytree = shutil.copytree

    def _spy_copytree(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(src).name == "temp_extraction":
            archive_existed_during_copytree.append(
                (Path(src).parent / "temp_asset").exists()
            )
        return orig_copytree(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copytree", _spy_copytree)

    orig_symlink = os.symlink

    def _safe_symlink(src: Any, dst: Any) -> None:
        try:
            orig_symlink(src, dst)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                shutil.copyfile(src, dst)
            else:
                raise

    monkeypatch.setattr(os, "symlink", _safe_symlink)

    bin_dir = tmp_path / "bin"
    lib_dir = tmp_path / "lib"
    GHReleaseInstaller.install(
        repo="org/mytool",
        binary_names=["mytool"],
        bin_location=bin_dir,
        lib_location=lib_dir,
        version="v1.0.0",
    )

    assert archive_existed_during_copytree == [False]
    assert (bin_dir / "mytool").exists()
