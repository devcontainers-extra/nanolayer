import json
import logging
import platform
import re
from collections.abc import Callable
from enum import Enum
from typing import Any
from urllib.error import HTTPError

from pydantic import BaseModel, ConfigDict

from nanolayer.utils.github import github_urlopen
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

logger = logging.getLogger(__name__)


class AssetResolver:
    # Match filename tokens, not substrings of tool names or version numbers.
    ARCH_REGEX_MAP = {
        LinuxInformationDesk.Architecture.ARMV5: r"armv5(?:te)?",
        LinuxInformationDesk.Architecture.ARMV6: r"armv6(?:hf|l)?",
        LinuxInformationDesk.Architecture.ARMV7: r"armv7(?:hf|l)?",
        LinuxInformationDesk.Architecture.ARMHF: r"armhf",
        LinuxInformationDesk.Architecture.I386: r"i?386|x86[_-]32|x86(?![_-]64)",
        LinuxInformationDesk.Architecture.I686: r"i?686",
        LinuxInformationDesk.Architecture.ARM32: r"arm32|armel|armeb|armv8l",
        LinuxInformationDesk.Architecture.ARM64: r"arm[_-]?64|aarch[_-]?64",
        LinuxInformationDesk.Architecture.S390: r"s390x?|s390[_-]?64",
        LinuxInformationDesk.Architecture.PPC64: r"ppc|ppc(?:le)?[_-]?64(?:le)?|powerpc(?:64)?(?:le)?",
        LinuxInformationDesk.Architecture.RISCV64: r"riscv(?:64(?:gc)?)?",
        LinuxInformationDesk.Architecture.LOONGARCH64: r"loongarch64|loong64",
        LinuxInformationDesk.Architecture.MIPS: r"mips(?:64)?(?:el)?",
        LinuxInformationDesk.Architecture.SPARC: r"sparc(?:64)?",
        LinuxInformationDesk.Architecture.x86_64: r"amd64|x64|x86[_-]64",
    }
    GENERIC_ARM = r"arm(?![_-]64)|(?:gnu|musl)?eabi(?:hf)?"
    GLIBC = r"gnu(?:eabi(?:hf)?|abi64|abin32)?|glibc(?:\d+)?"
    MUSL = r"(?:lib)?musl(?:eabi(?:hf)?)?"
    EXPLICIT_32BIT_X86 = r"i?386|i?686|x86[_-]32|32[-_]?bit"
    BARE_X86 = r"x86(?![_-]64)"
    COMPACT_PLATFORM_ARCH_REGEX = re.compile(
        r"(?i)(?<![a-z0-9])"
        r"(linux|darwin|macos|osx|windows|win|freebsd|netbsd|openbsd)"
        r"(amd64|x86[_-]?64|x64|x86|arm[_-]?64|aarch[_-]?64|armv[567](?:hf|l)?|armhf|arm32|arm"
        r"|i?386|i?686|ppc64(?:le)?|s390x?|riscv64|loongarch64|loong64"
        r"|mips(?:64)?(?:el)?|sparc(?:64)?)"
        r"(?![a-z0-9])"
    )
    OPTIONAL_BUILD_FLAVORS = r"sqlite|cgo|nocgo"
    ARCHIVE_SUFFIX = re.compile(
        r"(?i)(?:\.tar\.(?:gz|bz2|xz|zst)|\.(?:tar|tgz|tbz2|txz|zip|gz|bz2|xz|zst))$"
    )
    FORMAT_PREFERENCE_ORDER = (
        ".tar.gz",
        ".tgz",
        ".zip",
        ".tar.xz",
        ".txz",
        ".tar.bz2",
        ".tbz2",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        "",
        ".tar.zst",
        ".zst",
    )

    VARIANT_SUFFIX = re.compile(
        r"(?i)[_.-](?:baseline|profile|profiling|fips|standard)(?=[_.-]|$)"
    )

    class PlatformType(Enum):
        WINDOWS = "WINDOWS"
        LINUX = "LINUX"
        OSX = "OSX"
        IOS = "IOS"
        ANDROID = "ANDROID"
        TVOS = "TVOS"
        ILLUMOS = "ILLUMOS"
        SOLARIS = "SOLARIS"
        FREEBSD = "FREEBSD"
        NETBSD = "NETBSD"
        WASI = "WASI"
        BROWSER = "BROWSER"
        MACCATALYST = "MACCATALYST"

    BITNESS_REGEX_MAP = {
        LinuxInformationDesk.Bitness.B32BIT: r"32[-_]?bit",
        LinuxInformationDesk.Bitness.B64BIT: r"64[-_]?bit",
    }

    PLATFORM_REGEX_MAP = {
        PlatformType.WINDOWS: r"windows|win(?:32|64)?|msi|msixbundle|exe",
        PlatformType.LINUX: r"linux(?:32|64)?",
        PlatformType.ANDROID: r"android|androideabi",
        PlatformType.OSX: r"mac[_-]?os|osx(?:32|64)?|darwin|dmg",
        PlatformType.IOS: r"ios",
        PlatformType.TVOS: r"tvos",
        PlatformType.MACCATALYST: r"maccatalyst",
        PlatformType.ILLUMOS: r"illumos|omnios|openindiana|tribblix",
        PlatformType.SOLARIS: r"solaris|sunos",
        PlatformType.FREEBSD: r"freebsd",
        PlatformType.NETBSD: r"netbsd|openbsd|dragonfly",
        PlatformType.WASI: r"wasi",
    }

    MISC_REGEX_MAP = {
        "packages": r"(\.deb|\.rpm|\.pkg|\.apk|\.[Aa]ppImage|\.snap)",
        "checksums/signatures": r"(\.(?:sig|gpgsig)$|\.text$|\.txt$|[Cc]hecksums|sha256|sha512|\.sha1$|\.md5$)",
        "certificates": r"(\.pub$|\.pem$|\.crt$|\.asc$|pivkey|pkcs11key)",
        "metadata": r"(\.json$|\.sbom$|\.blockmap$)",
    }

    class AssetResolverError(Exception):
        pass

    class NoReleaseError(Exception):
        pass

    class ReleaseAsset(BaseModel):
        model_config = ConfigDict(extra="ignore")

        name: str
        browser_download_url: str
        label: str | None = None
        size: int

    @classmethod
    def _get_release_dict(cls, repo: str, tag: str) -> dict[str, Any]:
        try:
            with github_urlopen(
                f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
            ) as response:
                return json.loads(response.read())
        except HTTPError as e:
            if e.code == 404:
                e.close()
                raise cls.NoReleaseError(
                    f"no release exists for repo:{repo} and tag: {tag}"
                ) from e
            raise

    @classmethod
    def _get_release_assets(
        cls, repo: str, release_version: str, *, stable_only: bool = False
    ) -> list["AssetResolver.ReleaseAsset"]:
        release_dict = cls._get_release_dict(repo=repo, tag=release_version)
        # A Git tag does not reveal GitHub release state. Recheck metadata
        # here so the installer can retry via the Releases API if necessary.
        if release_dict.get("draft", False) or (
            stable_only and release_dict.get("prerelease", False)
        ):
            raise cls.NoReleaseError(
                f"No eligible published release for {repo} tag {release_version!r}"
            )
        return [
            cls.ReleaseAsset.model_validate(asset) for asset in release_dict["assets"]
        ]

    @classmethod
    def _normalize_name(cls, name: str) -> str:
        return cls.COMPACT_PLATFORM_ARCH_REGEX.sub(r"\1_\2", name)

    @classmethod
    def _has_token(cls, pattern: str, name: str) -> bool:
        normalized = cls._normalize_name(name)
        return (
            re.search(rf"(?<![a-z0-9])(?:{pattern})(?![a-z0-9])", normalized, re.I)
            is not None
        )

    @classmethod
    def _architectures(
        cls, name: str, *, bare_x86_as_x86_64: bool = False
    ) -> set[LinuxInformationDesk.Architecture]:
        markers = {
            arch for arch, regex in cls.ARCH_REGEX_MAP.items()
            if cls._has_token(regex, name)
        }
        if (
            bare_x86_as_x86_64
            and LinuxInformationDesk.Architecture.I386 in markers
            and cls._has_token(cls.BARE_X86, name)
            and not cls._has_token(cls.EXPLICIT_32BIT_X86, name)
        ):
            markers.discard(LinuxInformationDesk.Architecture.I386)
            markers.add(LinuxInformationDesk.Architecture.x86_64)
        if cls._has_token(cls.GENERIC_ARM, name) and markers.isdisjoint({
            LinuxInformationDesk.Architecture.ARMV5,
            LinuxInformationDesk.Architecture.ARMV6,
            LinuxInformationDesk.Architecture.ARMV7,
            LinuxInformationDesk.Architecture.ARMHF,
            LinuxInformationDesk.Architecture.ARM32,
        }):
            # Bare arm / EABI is not evidence of ARM64.
            markers.add(LinuxInformationDesk.Architecture.ARM32)
        if not markers and cls._has_token(
            cls.BITNESS_REGEX_MAP[LinuxInformationDesk.Bitness.B64BIT], name
        ):
            # GoReleaser-style "64bit" without another arch token denotes x86_64.
            markers.add(LinuxInformationDesk.Architecture.x86_64)
        return markers

    @staticmethod
    def _target_abi(
        distro: LinuxInformationDesk.LinuxReleaseID | None,
        distro_like: LinuxInformationDesk.LinuxReleaseID | None,
    ) -> str:
        if LinuxInformationDesk.LinuxReleaseID.alpine in (distro, distro_like):
            return "musl"
        libc = platform.libc_ver()[0].lower()
        if libc in {"glibc", "musl"}:
            return libc
        if distro is not None or distro_like is not None:
            return "glibc"
        return "unknown ABI"

    @classmethod
    def resolve(
        cls,
        repo: str,
        release_version: str,
        binary_names: list[str],
        asset_regex: str | None = None,
        filter_assets_by_architecture: bool = True,
        filter_assets_by_platform: bool = True,
        filter_assets_by_misc: bool = True,
        filter_assets_by_bitness: bool = True,
        *,
        stable_only: bool = False,
    ) -> "AssetResolver.ReleaseAsset":
        arch = LinuxInformationDesk.get_architecture()
        bitness = LinuxInformationDesk.get_bitness()
        try:
            distro = LinuxInformationDesk.get_release_id()
            distro_like = LinuxInformationDesk.get_release_id(id_like=True)
        except (FileNotFoundError, KeyError):
            distro = distro_like = None
        abi = cls._target_abi(distro, distro_like)
        distro_name = distro.value if distro else "unknown distro"
        target = f"Linux/{arch.value}/{bitness.value}/{distro_name}/{abi}"
        context = f"{repo} tag {release_version!r} on {target}"
        all_assets = cls._get_release_assets(
            repo, release_version, stable_only=stable_only
        )
        assets = all_assets
        if asset_regex is not None:
            regex = re.compile(asset_regex)
            assets = [asset for asset in assets if regex.search(asset.name)]
            if not assets:
                raise cls.AssetResolverError(
                    f"No matches found for --asset-regex {asset_regex!r}: {context}"
                )

        linux_or_neutral_assets = [
            asset
            for asset in all_assets
            if not any(
                cls._has_token(pattern, asset.name)
                for os_type, pattern in cls.PLATFORM_REGEX_MAP.items()
                if os_type != cls.PlatformType.LINUX
            )
            and not any(
                re.search(pattern, asset.name, re.I)
                for pattern in cls.MISC_REGEX_MAP.values()
            )
        ]
        arch_reference_assets = linux_or_neutral_assets or all_assets
        bare_x86_as_x86_64 = (
            arch == LinuxInformationDesk.Architecture.x86_64
            and not any(
                LinuxInformationDesk.Architecture.x86_64 in cls._architectures(a.name)
                for a in arch_reference_assets
            )
        )

        # Compatibility checks are mandatory unless that category was disabled.
        compatible = []
        rejected = []
        for asset in assets:
            name = asset.name
            reason = None
            if filter_assets_by_architecture and (
                cls._architectures(name, bare_x86_as_x86_64=bare_x86_as_x86_64)
                - {arch}
            ):
                reason = "incompatible architecture"
            elif filter_assets_by_platform and any(
                cls._has_token(pattern, name)
                for os_type, pattern in cls.PLATFORM_REGEX_MAP.items()
                if os_type != cls.PlatformType.LINUX
            ):
                reason = "incompatible platform"
            elif (
                filter_assets_by_platform and abi == "musl"
                and cls._has_token(cls.GLIBC, name)
            ):
                reason = "GNU/glibc ABI is incompatible with musl"
            elif filter_assets_by_bitness and any(
                cls._has_token(pattern, name)
                for width, pattern in cls.BITNESS_REGEX_MAP.items()
                if width != bitness
            ):
                reason = "incompatible bitness"
            elif filter_assets_by_misc:
                for kind, pattern in cls.MISC_REGEX_MAP.items():
                    if re.search(pattern, name, re.I):
                        reason = f"non-payload ({kind})"
                        break
            if reason is None:
                compatible.append(asset)
            else:
                rejected.append(f"{name!r}: {reason}")
                logger.debug("Rejected %s: %s", name, reason)
        if not compatible:
            details = "; ".join(sorted(rejected)) or "release has no assets"
            raise cls.AssetResolverError(f"No matches found: {context}. {details}")
        assets = compatible

        # Match requested names together, never sequentially by CLI argument order.
        # Longer literals precede shorter ones at the same position; finditer also
        # avoids counting 'buf' inside the matched name 'protoc-gen-buf-lint'.
        names = sorted(
            {name.lower() for name in binary_names if name}, key=lambda n: (-len(n), n)
        )
        if names:
            alternatives = "|".join(map(re.escape, names))
            component = re.compile(rf"(?<![a-z0-9])(?:{alternatives})(?![a-z0-9])", re.I)
            hits = [
                {match[0].lower() for match in component.finditer(asset.name)}
                for asset in assets
            ]
            observed = set().union(*hits)
            if observed:
                matching = [asset for asset, found in zip(assets, hits) if found == observed]
                if not matching:
                    candidates = sorted(
                        asset.name for asset, found in zip(assets, hits) if found
                    )
                    raise cls.AssetResolverError(
                        f"Separate assets for requested binaries {sorted(observed)}: {context}. "
                        f"Candidates: {candidates}. Install the tools separately or use "
                        "--asset-regex to select a verified shared archive."
                    )
                assets = matching

        # Preferences can narrow compatible candidates, never revive rejected ones.
        def prefer(predicate: Callable[[str], bool]) -> None:
            nonlocal assets
            assets = [asset for asset in assets if predicate(asset.name)] or assets

        if filter_assets_by_architecture:
            prefer(
                lambda name: arch
                in cls._architectures(name, bare_x86_as_x86_64=bare_x86_as_x86_64)
            )
        if filter_assets_by_platform:
            prefer(lambda name: cls._has_token(
                cls.PLATFORM_REGEX_MAP[cls.PlatformType.LINUX], name
            ))
            if abi == "musl":
                prefer(lambda name: cls._has_token(cls.MUSL + "|alpine", name))
                prefer(lambda name: cls._has_token(r"static", name))
            elif abi == "glibc":
                prefer(lambda name: cls._has_token(cls.GLIBC, name))
                # A musl label does not prove a dynamic musl requirement (e.g.
                # static builds). Keep it eligible, but prefer a neutral name.
                prefer(lambda name: not cls._has_token(cls.MUSL + "|alpine", name))
                prefer(lambda name: not cls._has_token(r"static", name))
            for distro_hint in (distro, distro_like):
                if distro_hint is not None:
                    hint = distro_hint.value

                    def _matches_distro(name: str, expected: str = hint) -> bool:
                        return cls._has_token(expected, name)

                    prefer(_matches_distro)

        if len(assets) > 1:
            prefer(lambda name: not cls._has_token(cls.OPTIONAL_BUILD_FLAVORS, name))

        if len(assets) > 1:
            candidates = sorted(asset.name for asset in assets)
            stems = {cls.ARCHIVE_SUFFIX.sub("", name) for name in candidates}
            if len(stems) == 1 and len(set(candidates)) > 1:
                def format_rank(asset: "AssetResolver.ReleaseAsset") -> tuple[int, str]:
                    match = cls.ARCHIVE_SUFFIX.search(asset.name)
                    suffix = match.group(0).lower() if match else ""
                    try:
                        rank = cls.FORMAT_PREFERENCE_ORDER.index(suffix)
                    except ValueError:
                        rank = len(cls.FORMAT_PREFERENCE_ORDER)
                    return (rank, asset.name)

                return min(assets, key=format_rank)
            if len(stems) > 1 and len({cls.VARIANT_SUFFIX.sub("", stem) for stem in stems}) == 1:
                tie = "variant tie"
            else:
                tie = "unresolved component or variant tie"
            raise cls.AssetResolverError(
                f"Too many matches found ({tie}): {context}. Surviving assets: "
                f"{candidates}. Use --asset-regex to name the intended compatible asset."
            )
        return assets[0]
