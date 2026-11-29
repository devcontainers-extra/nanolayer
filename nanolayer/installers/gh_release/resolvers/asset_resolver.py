import json
import logging
import re
from copy import deepcopy
from enum import Enum
from typing import Any, Optional
from urllib.error import HTTPError

from pydantic import BaseModel, ConfigDict

from nanolayer.utils.github import github_urlopen
from nanolayer.utils.linux_information_desk import LinuxInformationDesk

logger = logging.getLogger(__name__)


class AssetResolver:
    ARCH_REGEX_MAP = {
        LinuxInformationDesk.Architecture.ARMV5: r"([Aa][Rr][Mm]v5)",
        LinuxInformationDesk.Architecture.ARMV6: r"([Aa][Rr][Mm]v6)",
        LinuxInformationDesk.Architecture.ARMV7: r"([Aa][Rr][Mm]v7)",
        LinuxInformationDesk.Architecture.ARMHF: r"([Aa][Rr][Mm]hf)",
        LinuxInformationDesk.Architecture.I386: r"(i386|\-386|_386)",
        LinuxInformationDesk.Architecture.I686: r"(i686|\-686|_686)",
        LinuxInformationDesk.Architecture.ARM32: r"([Aa]rm32|ARM32|[Aa]rmel|ARMEL|[Ee]abi(hf)?|EABI(HF)?)",
        LinuxInformationDesk.Architecture.ARM64: r"([Aa]rm64|ARM64|[Aa]arch64|AARCH64)",
        LinuxInformationDesk.Architecture.S390: r"(s390x|s390)",
        LinuxInformationDesk.Architecture.PPC64: r"(\-ppc|ppc64|PPC64|_ppc)",
        LinuxInformationDesk.Architecture.x86_64: r"([Aa]md64|\-x64|x64|x86[_-]64)",
    }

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
        LinuxInformationDesk.Bitness.B32BIT: r"(32[Bb]it|32\-[Bb]it)",
        LinuxInformationDesk.Bitness.B64BIT: r"(64[Bb]it|64\-[Bb]it)",
    }

    PLATFORM_REGEX_MAP = {
        PlatformType.WINDOWS: r"(windows|Windows|WINDOWS|win32|\-win\-|\.msi$|.msixbundle$|\.exe$)",
        PlatformType.LINUX: r"([Ll]inux)",
        PlatformType.ANDROID: r"([Aa]ndroid)",
        PlatformType.OSX: r"([Mm]ac[Oo][Ss]|[Mm]ac\-[Oo][Ss]|\-osx\-|_osx_|[Dd]arwin|\.dmg)",
        PlatformType.ILLUMOS: r"([Ii]llumos|[Oo]mni[oO][sS]|[Oo]pen[Ii]ndiana|[Tt]ribblix)",
    }

    DISTRO_REGEX_MAP = {
        enum: f"(?i)({enum.value})" for enum in LinuxInformationDesk.LinuxReleaseID
    }
    DISTRO_REGEX_MAP[
        LinuxInformationDesk.LinuxReleaseID.alpine
    ] = r"(?i)(alpine|musl)"  # adding musl to alpine "tells"

    MISC_REGEX_MAP = {
        "packages": r"(\.deb|\.rpm|\.pkg|\.apk|\.[Aa]ppImage|\.snap)",
        "checksums": r"(\.sig$|\.text$|\.txt$|[Cc]hecksums|sha256|sha512|\.sha1$|\.md5$)",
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
        label: Optional[str] = None
        size: int

    class FindAllRegexFilter:
        def __init__(
            self, name: str, regex: str, negative: bool, verbose: bool = True
        ) -> None:
            self.name = name
            self.regex = regex
            self.negative = negative
            self.verbose = verbose

        def __call__(self, asset: "AssetResolver.ReleaseAsset") -> bool:
            matches = len(re.findall(self.regex, asset.name))
            result = matches > 0 if not self.negative else matches == 0
            if self.verbose and not result:
                print(
                    f"'{asset.name}' filtered by '{self.regex}' {'(negative)' if self.negative else ''}"
                )
            return result

    class MatchRegexFilter:
        def __init__(
            self, name: str, regex: str, negative: bool, verbose: bool = True
        ) -> None:
            self.name = name
            self.regex = regex
            self.negative = negative
            self.verbose = verbose

        def __call__(self, asset: "AssetResolver.ReleaseAsset") -> bool:
            match = re.match(self.regex, asset.name)
            result = match is not None if not self.negative else match is None
            if self.verbose and not result:
                print(
                    f"'{asset.name}' filtered by '{self.regex}' {'(negative)' if self.negative else ''}"
                )
            return result

    @classmethod
    def _get_release_dict(cls, repo: str, tag: str) -> dict[str, Any]:
        try:
            with github_urlopen(
                f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
            ) as response:
                return json.loads(response.read())
        except HTTPError as e:
            if e.code == 404:
                raise cls.NoReleaseError(
                    f"no release exists for repo:{repo} and tag: {tag}"
                ) from e
            raise

    @classmethod
    def _get_release_assets(
        cls, repo: str, release_version: str
    ) -> list["AssetResolver.ReleaseAsset"]:
        release_dict = cls._get_release_dict(repo=repo, tag=release_version)
        return [
            cls.ReleaseAsset.model_validate(asset) for asset in release_dict["assets"]
        ]

    @classmethod
    def resolve(
        cls,
        repo: str,
        release_version: str,
        binary_names: list[str],
        asset_regex: Optional[str] = None,
        filter_assets_by_architecture: bool = True,
        filter_assets_by_platform: bool = True,
        filter_assets_by_misc: bool = True,
        filter_assets_by_bitness: bool = True,
    ) -> "AssetResolver.ReleaseAsset":
        arch = LinuxInformationDesk.get_architecture()

        assets = cls._get_release_assets(repo=repo, release_version=release_version)

        if asset_regex is not None:
            assets = list(
                filter(
                    cls.FindAllRegexFilter(
                        name="user asset regex", regex=asset_regex, negative=False
                    ),
                    assets,
                )
            )
            if len(assets) == 1:
                return assets[0]

            if len(assets) == 0:
                raise cls.AssetResolverError(
                    f"no matches found for asset regex: {asset_regex}"
                )

            logger.warning(
                "asset regex: %s has filtered assets down to %s candidates: %s. Proceeding to builtin filters",
                asset_regex,
                len(assets),
                str([asset.name for asset in assets]),
            )

        if filter_assets_by_architecture:
            bad_architecture_regexes = deepcopy(cls.ARCH_REGEX_MAP)
            bad_architecture_regexes.pop(arch, None)
            negative_architecture_filters = [
                cls.FindAllRegexFilter(name=name.value, regex=regex, negative=True)
                for name, regex in bad_architecture_regexes.items()
            ]
        else:
            negative_architecture_filters = []

        if filter_assets_by_misc:
            negative_misc_filters = [
                cls.FindAllRegexFilter(name=name, regex=regex, negative=True)
                for name, regex in cls.MISC_REGEX_MAP.items()
            ]
        else:
            negative_misc_filters = []

        if filter_assets_by_platform:
            bad_platform_regexes = deepcopy(cls.PLATFORM_REGEX_MAP)
            bad_platform_regexes.pop(cls.PlatformType.LINUX, None)
            negative_platform_filters = [
                cls.FindAllRegexFilter(name=name.value, regex=regex, negative=True)
                for name, regex in bad_platform_regexes.items()
            ]
        else:
            negative_platform_filters = []

        if filter_assets_by_bitness:
            bad_bitness_regexes = deepcopy(cls.BITNESS_REGEX_MAP)
            bad_bitness_regexes.pop(LinuxInformationDesk.get_bitness(), None)
            negative_bitness_filters = [
                cls.FindAllRegexFilter(name=name.value, regex=regex, negative=True)
                for name, regex in bad_bitness_regexes.items()
            ]
        else:
            negative_bitness_filters = []

        all_negative_filters = (
            negative_architecture_filters
            + negative_misc_filters
            + negative_platform_filters
            + negative_bitness_filters
        )
        assets = [
            asset for asset in assets if all(f(asset) for f in all_negative_filters)
        ]

        if len(assets) == 1:
            return assets[0]
        if len(assets) == 0:
            raise cls.AssetResolverError("No matches found")

        # Positive filters are run one by one so we can discard any that filter out all remaining assets.
        positive_filters = [
            cls.FindAllRegexFilter(
                name=f"contains binary name: {binary_name}",
                regex=f".*{binary_name}.*",
                negative=False,
            )
            for binary_name in binary_names
        ]

        if arch in cls.ARCH_REGEX_MAP:
            positive_filters.append(
                cls.FindAllRegexFilter(
                    name=arch.value, regex=cls.ARCH_REGEX_MAP[arch], negative=False
                )
            )

        positive_filters.append(
            cls.FindAllRegexFilter(
                name=cls.PlatformType.LINUX.value,
                regex=cls.PLATFORM_REGEX_MAP[cls.PlatformType.LINUX],
                negative=False,
            )
        )

        release_id = LinuxInformationDesk.get_release_id()
        release_id_like = LinuxInformationDesk.get_release_id(id_like=True)

        if release_id is not None:
            positive_filters.append(
                cls.FindAllRegexFilter(
                    name="prefer own distro",
                    regex=cls.DISTRO_REGEX_MAP[release_id],
                    negative=False,
                )
            )

        positive_filters.append(
            cls.FindAllRegexFilter(
                name="prefer static",
                regex=".*static.*",
                negative=False,
            )
        )

        if release_id_like is not None:
            positive_filters.append(
                cls.FindAllRegexFilter(
                    name="prefer own distro-like",
                    regex=cls.DISTRO_REGEX_MAP[release_id_like],
                    negative=False,
                )
            )

        # if arm64 - accept also simple "arm/ARM" mentions
        if arch == LinuxInformationDesk.Architecture.ARM64:
            positive_filters.append(
                cls.FindAllRegexFilter(
                    name="prefer arm64 shorthand",
                    regex=r"\-ARM\-?|\-arm\-",
                    negative=False,
                )
            )

        bad_distros_regexes = {
            key: val
            for key, val in cls.DISTRO_REGEX_MAP.items()
            if key not in (release_id, release_id_like)
        }
        for bad_distro_id, bad_distro_regex in bad_distros_regexes.items():
            positive_filters.append(
                cls.FindAllRegexFilter(
                    name=f"prefer non {bad_distro_id}",
                    regex=bad_distro_regex,
                    negative=True,
                )
            )

        positive_filters.append(
            cls.FindAllRegexFilter(
                name="prefer self-contained over fxdependent",
                regex=r"(?i)(fxdependent)",
                negative=True,
            )
        )
        
        for positive_filter in positive_filters:
            filtered_assets = [
                asset for asset in assets if positive_filter(asset)
            ]
            if filtered_assets:
                assets = filtered_assets

        if len(assets) > 1:
            raise cls.AssetResolverError(
                f"Too many matches found: {str([asset.name for asset in assets])}"
            )

        return assets[0]