import ast
import platform
import re
from types import SimpleNamespace
from typing import Optional

import pytest

from nanolayer.installers.gh_release.resolvers.asset_resolver import AssetResolver
from nanolayer.installers.gh_release.resolvers.release_resolver import ReleaseResolver
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

STARSHIP_ASSETS = [
    "starship-aarch64-unknown-linux-musl.tar.gz",
    "starship-aarch64-unknown-linux-musl.tar.gz.sha256",
    "starship-arm-unknown-linux-musleabihf.tar.gz",
    "starship-arm-unknown-linux-musleabihf.tar.gz.sha256",
    "starship-x86_64-unknown-linux-gnu.tar.gz",
    "starship-x86_64-unknown-linux-musl.tar.gz",
    "starship-x86_64-apple-darwin.tar.gz",
]

RIPGREP_ASSETS = [
    "ripgrep-16.0.0-aarch64-apple-darwin.tar.gz",
    "ripgrep-16.0.0-aarch64-unknown-linux-gnu.tar.gz",
    "ripgrep-16.0.0-aarch64-unknown-linux-gnu.tar.gz.sha256",
    "ripgrep-16.0.0-armv7-unknown-linux-gnueabihf.tar.gz",
    "ripgrep-16.0.0-i686-unknown-linux-gnu.tar.gz",
    "ripgrep-16.0.0-powerpc64-unknown-linux-gnu.tar.gz",
    "ripgrep-16.0.0-riscv64gc-unknown-linux-gnu.tar.gz",
    "ripgrep-16.0.0-s390x-unknown-linux-gnu.tar.gz",
    "ripgrep-16.0.0-x86_64-apple-darwin.tar.gz",
    "ripgrep-16.0.0-x86_64-pc-windows-gnu.zip",
    "ripgrep-16.0.0-x86_64-pc-windows-msvc.zip",
    "ripgrep-16.0.0-x86_64-unknown-linux-musl.tar.gz",
    "ripgrep_16.0.0-1_amd64.deb",
]

PROTOC_ASSETS = [
    "protoc-29.3-linux-aarch_64.zip",
    "protoc-29.3-linux-ppcle_64.zip",
    "protoc-29.3-linux-s390_64.zip",
    "protoc-29.3-linux-x86_32.zip",
    "protoc-29.3-linux-x86_64.zip",
    "protoc-29.3-osx-aarch_64.zip",
    "protoc-29.3-osx-universal_binary.zip",
    "protoc-29.3-osx-x86_64.zip",
    "protoc-29.3-win32.zip",
    "protoc-29.3-win64.zip",
]

UV_ASSETS = [
    "uv-aarch64-unknown-linux-gnu.tar.gz",
    "uv-aarch64-unknown-linux-musl.tar.gz",
    "uv-arm-unknown-linux-musleabihf.tar.gz",
    "uv-armv7-unknown-linux-gnueabihf.tar.gz",
    "uv-powerpc64le-unknown-linux-gnu.tar.gz",
    "uv-riscv64gc-unknown-linux-gnu.tar.gz",
    "uv-s390x-unknown-linux-gnu.tar.gz",
    "uv-x86_64-unknown-linux-gnu.tar.gz",
    "uv-x86_64-unknown-linux-musl.tar.gz",
]


def _mock_env(
    monkeypatch: pytest.MonkeyPatch,
    arch: LinuxInformationDesk.Architecture,
    asset_names: list[str],
    distro: Optional[
        LinuxInformationDesk.LinuxReleaseID
    ] = LinuxInformationDesk.LinuxReleaseID.debian,
) -> None:
    monkeypatch.setattr(platform, "libc_ver", lambda: ("", ""))
    monkeypatch.setattr(
        LinuxInformationDesk, "get_architecture", classmethod(lambda cls: arch)
    )
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_bitness",
        classmethod(lambda cls: LinuxInformationDesk.Bitness.B64BIT),
    )
    monkeypatch.setattr(
        LinuxInformationDesk,
        "get_release_id",
        classmethod(lambda cls, id_like=False: distro),
    )
    monkeypatch.setattr(
        AssetResolver,
        "_get_release_assets",
        classmethod(
            lambda cls, repo, release_version, **kwargs: [
                SimpleNamespace(name=n) for n in asset_names
            ]
        ),
    )


def test_arm64_prefers_aarch64_over_32bit_arm_eabihf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.ARM64, STARSHIP_ASSETS)

    resolved = AssetResolver.resolve(
        repo="starship/starship",
        release_version="v1.27.0",
        binary_names=["starship"],
    )
    assert resolved.name == "starship-aarch64-unknown-linux-musl.tar.gz"


def test_x86_64_excludes_aarch64_assets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "starship-aarch64-unknown-linux-musl.tar.gz",
            "starship-x86_64-unknown-linux-gnu.tar.gz",
        ],
    )

    resolved = AssetResolver.resolve(
        repo="starship/starship",
        release_version="v1.27.0",
        binary_names=["starship"],
    )
    assert resolved.name == "starship-x86_64-unknown-linux-gnu.tar.gz"


def test_arm64_does_not_treat_generic_arm_as_arm64(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.ARM64,
        [
            "tool-linux-arm.tar.gz",
            "tool-linux-amd64.tar.gz",
        ],
    )

    with pytest.raises(AssetResolver.AssetResolverError, match="incompatible architecture"):
        AssetResolver.resolve("example/tool", "v1.0.0", ["tool"])


def test_arm64_selects_aarch64_and_excludes_riscv64_and_powerpc64(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.ARM64, RIPGREP_ASSETS)

    resolved = AssetResolver.resolve(
        repo="BurntSushi/ripgrep",
        release_version="16.0.0",
        binary_names=["rg"],
    )
    assert resolved.name == "ripgrep-16.0.0-aarch64-unknown-linux-gnu.tar.gz"


def test_arm64_rejects_foreign_architectures_when_arm64_asset_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.ARM64,
        [
            "tool-x86_64-unknown-linux-gnu.tar.gz",
            "tool-riscv64gc-unknown-linux-gnu.tar.gz",
            "tool-loongarch64-unknown-linux-gnu.tar.gz",
            "tool-powerpc64le-unknown-linux-gnu.tar.gz",
            "tool-armeb-unknown-linux-gnueabi.tar.gz",
            "tool-aarch64-unknown-freebsd.tar.gz",
        ],
    )

    with pytest.raises(AssetResolver.AssetResolverError, match="No matches found"):
        AssetResolver.resolve(
            repo="example/tool",
            release_version="v1.0.0",
            binary_names=["tool"],
        )


def test_protoc_underscore_arch_and_platform_filtering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.ARM64, PROTOC_ASSETS)
    resolved_arm64 = AssetResolver.resolve(
        repo="protocolbuffers/protobuf",
        release_version="v29.3",
        binary_names=["protoc"],
    )
    assert resolved_arm64.name == "protoc-29.3-linux-aarch_64.zip"

    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, PROTOC_ASSETS)
    resolved_x86_64 = AssetResolver.resolve(
        repo="protocolbuffers/protobuf",
        release_version="v29.3",
        binary_names=["protoc"],
    )
    assert resolved_x86_64.name == "protoc-29.3-linux-x86_64.zip"


def test_arm64_prefers_gnu_on_debian_and_musl_on_alpine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.ARM64,
        UV_ASSETS,
        distro=LinuxInformationDesk.LinuxReleaseID.debian,
    )
    resolved_debian = AssetResolver.resolve(
        repo="astral-sh/uv",
        release_version="0.6.0",
        binary_names=["uv"],
    )
    assert resolved_debian.name == "uv-aarch64-unknown-linux-gnu.tar.gz"

    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.ARM64,
        UV_ASSETS,
        distro=LinuxInformationDesk.LinuxReleaseID.alpine,
    )
    resolved_alpine = AssetResolver.resolve(
        repo="astral-sh/uv",
        release_version="0.6.0",
        binary_names=["uv"],
    )
    assert resolved_alpine.name == "uv-aarch64-unknown-linux-musl.tar.gz"


@pytest.mark.parametrize(
    "name,reason,switch",
    [
        ("ripgrep-15.1.0-x86_64-unknown-linux-musl.tar.gz", "incompatible architecture", "architecture"),
        ("tool-aarch64-apple-darwin.zip", "incompatible platform", "platform"),
        ("tool-linux-aarch64-32bit.tar.gz", "incompatible bitness", "bitness"),
        ("tofu_1.13.12_linux_arm64.zip.gpgsig", "non-payload (checksums/signatures)", "misc"),
    ],
)
def test_singleton_override_still_checks_compatibility(
    monkeypatch: pytest.MonkeyPatch, name: str, reason: str, switch: str,
) -> None:
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.ARM64, [name, "other"])
    regex = "^" + re.escape(name) + "$"
    with pytest.raises(AssetResolver.AssetResolverError, match=re.escape(reason)) as error:
        AssetResolver.resolve("example/tool", "v1.0.0", ["tool"], asset_regex=regex)
    assert repr(name) in str(error.value)
    assert AssetResolver.resolve(
        "example/tool", "v1.0.0", ["tool"], asset_regex=regex,
        **{f"filter_assets_by_{switch}": False},
    ).name == name


def _assert_tie(repo, tag, binary, expected, kind):
    with pytest.raises(AssetResolver.AssetResolverError) as error:
        AssetResolver.resolve(repo, tag, [binary])
    message = str(error.value)
    assert f"Too many matches found ({kind}): {repo} tag {tag!r}" in message
    assert "Linux/x86_64/64bit/debian/glibc" in message
    assert "--asset-regex" in message
    candidates = message.split("Surviving assets: ", 1)[1].split(". Use ", 1)[0]
    assert ast.literal_eval(candidates) == sorted(expected)
    return message


def test_opentofu_discards_sidecars_and_prefers_tar_gz_in_any_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Compact filename subset from release_assets.csv; no upstream data fetched.
    payloads = ["tofu_1.13.12_linux_amd64.tar.gz", "tofu_1.13.12_linux_amd64.zip"]
    assets = payloads + [
        name + suffix for name in payloads for suffix in (".sig", ".pem", ".gpgsig")
    ] + ["tofu_1.13.12_linux_arm64.zip"]
    for order in (assets, assets[::-1]):
        _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, order)
        assert AssetResolver.resolve("opentofu/opentofu", "v1.13.12", ["tofu"]).name == payloads[0]
    assert AssetResolver.resolve(
        "opentofu/opentofu", "v1.13.12", ["tofu"], asset_regex=r"\.zip$"
    ).name == payloads[1]


@pytest.mark.parametrize(
    "repo,tag,binary,candidates,excluded,expected",
    [
        (
            "jdx/mise", "v2026.12.11", "mise",
            ["mise-v2026.12.11-linux-x64" + suffix for suffix in ("", ".tar.gz", ".tar.xz", ".tar.zst")],
            ["mise.bash", "mise-v2026.12.11-linux-arm64.tar.gz", "mise-v2026.12.11-linux-x64-musl.tar.gz"],
            "mise-v2026.12.11-linux-x64.tar.gz",
        ),
        (
            "koalaman/shellcheck", "v0.12.0", "shellcheck",
            ["shellcheck-v0.12.0.linux.x86_64.tar.xz", "shellcheck-v0.12.0.linux.x86_64.tar.gz"],
            ["shellcheck-v0.12.0.linux.aarch64.tar.gz"],
            "shellcheck-v0.12.0.linux.x86_64.tar.gz",
        ),
        (
            "example/zip-vs-xz", "v1.0.0", "tool",
            ["tool-linux-x86_64.tar.xz", "tool-linux-x86_64.zip"],
            [],
            "tool-linux-x86_64.zip",
        ),
    ],
    ids=["mise-formats", "shellcheck-formats", "zip-over-tar-xz"],
)
def test_format_tie_uses_preference_hierarchy(monkeypatch, repo, tag, binary, candidates, excluded, expected):
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, excluded + candidates)
    assert AssetResolver.resolve(repo, tag, [binary]).name == expected


@pytest.mark.parametrize(
    "repo,tag,binary,expected,excluded,kind",
    [
        (
            "oven-sh/bun", "bun-v1.4.5", "bun",
            ["bun-linux-x64" + variant + ".zip" for variant in ("", "-baseline", "-profile", "-baseline-profile")],
            ["bun-linux-x64-android.zip", "bun-linux-x64-musl.zip"], "variant tie",
        ),
        (
            "anomalyco/opencode", "v2.6.3", "opencode",
            ["opencode-linux-x64.tar.gz", "opencode-linux-x64-baseline.tar.gz"],
            ["opencode-desktop-linux-amd64.deb", "opencode-linux-x64-musl.tar.gz"],
            "variant tie",
        ),
        (
            "cloudflare/cloudflared", "2026.12.2", "cloudflared",
            ["cloudflared-linux-amd64", "cloudflared-fips-linux-amd64"],
            ["cloudflared-linux-amd64.deb", "cloudflared-linux-arm64"], "variant tie",
        ),
    ],
    ids=["bun-variants", "opencode-baseline", "cloudflared-fips"],
)
def test_reports_variant_ties(monkeypatch, repo, tag, binary, expected, excluded, kind):
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, excluded + expected)
    _assert_tie(repo, tag, binary, expected, kind)


def test_ripgrep_musl_is_required_for_marked_abi_on_alpine_arm64(monkeypatch):
    repo = "BurntSushi/ripgrep"
    old = "ripgrep-15.1.0-aarch64-unknown-linux-gnu.tar.gz"
    arch = LinuxInformationDesk.Architecture.ARM64
    alpine = LinuxInformationDesk.LinuxReleaseID.alpine
    _mock_env(monkeypatch, arch, [old, old + ".sha256", "ripgrep-15.1.0-x86_64-unknown-linux-musl.tar.gz"], distro=alpine)
    with pytest.raises(AssetResolver.AssetResolverError) as error:
        AssetResolver.resolve(repo, "15.1.0", ["rg"])
    assert f"{old!r}: GNU/glibc ABI is incompatible with musl" in str(error.value)
    assert AssetResolver.resolve(
        repo, "15.1.0", ["rg"], filter_assets_by_platform=False,
    ).name == old

    musl = "ripgrep-15.2.0-aarch64-unknown-linux-musl.tar.gz"
    _mock_env(monkeypatch, arch, [musl + ".sha256", "ripgrep-15.2.0-aarch64-unknown-linux-gnu.tar.gz", musl], distro=alpine)
    assert AssetResolver.resolve(repo, "15.2.0", ["rg"]).name == musl


@pytest.mark.parametrize("name", ["tool-linux-arm64.tar.gz", "kubectx"])
def test_unmarked_abi_and_portable_script_remain_eligible(monkeypatch, name):
    _mock_env(
        monkeypatch, LinuxInformationDesk.Architecture.ARM64, [name],
        distro=LinuxInformationDesk.LinuxReleaseID.alpine,
    )
    assert AssetResolver.resolve("example/tool", "v1", ["tool"]).name == name


def test_requesting_separate_kubectx_and_kubens_assets_fails_in_both_orders(monkeypatch):
    payloads = ["kubectx_v0.11.0_linux_x86_64.tar.gz", "kubens_v0.11.0_linux_x86_64.tar.gz"]
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, ["kubectx", "kubens"] + payloads)
    repo, tag = "ahmetb/kubectx", "v0.11.0"
    messages = []
    for names in (["kubectx", "kubens"], ["kubens", "kubectx"]):
        with pytest.raises(AssetResolver.AssetResolverError, match="Separate assets for requested binaries") as error:
            AssetResolver.resolve(repo, tag, names)
        assert all(repr(name) in str(error.value) for name in payloads)
        messages.append(str(error.value))
    assert messages[0] == messages[1]
    assert AssetResolver.resolve(repo, tag, ["kubectx"]).name == payloads[0]
    assert AssetResolver.resolve(repo, tag, ["kubens"]).name == payloads[1]


def test_shared_buf_archive_candidate_is_order_independent(monkeypatch):
    payload = "buf-Linux-x86_64.tar.gz"
    _mock_env(monkeypatch, LinuxInformationDesk.Architecture.x86_64, [payload, "buf-Linux-aarch64.tar.gz"])
    for names in (["buf", "protoc-gen-buf-lint"], ["protoc-gen-buf-lint", "buf"]):
        assert AssetResolver.resolve("bufbuild/buf", "v1.50.0", names).name == payload


def test_misc_filters_apk_and_pem_sidecars(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "duf_0.8.1_linux_x86_64.apk",
            "duf_0.8.1_linux_x86_64.deb",
            "duf_0.8.1_linux_x86_64.rpm",
            "duf_0.8.1_linux_x86_64.tar.gz",
        ],
    )
    assert (
        AssetResolver.resolve("muesli/duf", "v0.8.1", ["duf"]).name
        == "duf_0.8.1_linux_x86_64.tar.gz"
    )

    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "caddy_2.9.0_linux_amd64.tar.gz",
            "caddy_2.9.0_linux_amd64.tar.gz.pem",
            "caddy_2.9.0_linux_amd64.tar.gz.sig",
        ],
    )
    assert (
        AssetResolver.resolve("caddyserver/caddy", "v2.9.0", ["caddy"]).name
        == "caddy_2.9.0_linux_amd64.tar.gz"
    )


def test_glibc_prefers_neutral_over_musl_when_no_gnu_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "cyclonedx-linux-musl-x64",
            "cyclonedx-linux-x64",
            "cyclonedx-linux-arm64",
        ],
        distro=LinuxInformationDesk.LinuxReleaseID.debian,
    )
    assert (
        AssetResolver.resolve("CycloneDX/cyclonedx-cli", "v0.27.2", ["cyclonedx"]).name
        == "cyclonedx-linux-x64"
    )


def test_release_resolver_handles_date_versions_and_tag_regex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert ReleaseResolver.valid_version("2024.05.12")
    monkeypatch.setattr(ReleaseResolver, "_git_exists", classmethod(lambda cls: True))
    monkeypatch.setattr(
        ReleaseResolver,
        "get_version_tags",
        classmethod(
            lambda cls, repo, release_tag_regex=None: [
                tag
                for tag in ["desktop-v2024.1.0", "cli-v2024.5.1", "cli-v2024.12.0"]
                if release_tag_regex is None or re.search(release_tag_regex, tag)
            ]
        ),
    )
    assert (
        ReleaseResolver.resolve(
            asked_version="latest",
            repo="bitwarden/clients",
            release_tag_regex=r"cli\-",
        )
        == "cli-v2024.12.0"
    )

    _mock_env(
        monkeypatch,
        LinuxInformationDesk.Architecture.x86_64,
        [
            "bw-linux-2024.12.0.zip",
            "bw-oss-linux-2024.12.0.zip",
            "bw-oss-macos-2024.12.0.zip",
        ],
    )
    assert (
        AssetResolver.resolve(
            "bitwarden/clients",
            "cli-v2024.12.0",
            ["bw"],
            asset_regex=r"^bw-oss-",
        ).name
        == "bw-oss-linux-2024.12.0.zip"
    )
