import json
import logging
import os
import re
import shutil
import subprocess
from typing import Optional
from urllib.error import HTTPError

from nanolayer.utils.github import github_urlopen

logger = logging.getLogger(__name__)


class ReleaseResolver:
    class ReleaseResolverError(Exception):
        pass

    class _GitRemoteError(Exception):
        pass

    GIT_VERSION_TAG_REGEX = r"(?:tags\/)([0-9A-Za-z+\-\_|.]+)\\?$"
    PRERELEASE_TAG_REGEX = re.compile(
        r"(?i)(?:(?:^|[-._/])(?:alpha|beta|rc|pre|preview|dev|nightly|canary|snapshot)(?:[-._]?\d+)*"
        r"|\d(?:alpha|beta|rc)\d*"
        r"|(?:^|[-._/])v?\d+\.\d+\.\d+-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)"
        r"(?:\+[0-9A-Za-z.-]+)?$"
    )
    SEMVER_TAG_REGEX = re.compile(
        r"^(?:.*?(?:[-_/.]|(?<=[A-Za-z])(?=\d)))??[vV]?"
        r"(?P<release>\d+(?:\.\d+)+)"
        r"(?:-(?P<hyphen_pre>[0-9A-Za-z][0-9A-Za-z._-]*)"
        r"|[_.]?(?P<alpha_pre>[A-Za-z][0-9A-Za-z._-]*))?"
        r"(?:\+[0-9A-Za-z.-]+)?$"
    )

    @classmethod
    def is_prerelease_tag(cls, tag: str) -> bool:
        return cls.PRERELEASE_TAG_REGEX.search(tag) is not None

    @classmethod
    def _filter_tags_by_regex(cls, tags: list[str], regex: str) -> list[str]:
        return [tag for tag in tags if re.match(regex, tag) is not None]

    @classmethod
    def get_version_tags(
        cls, repo: str, release_tag_regex: Optional[str] = None
    ) -> list[str]:
        if not cls._git_exists():
            return []

        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"

        response = subprocess.run(
            ["git", "ls-remote", "--tags", f"https://github.com/{repo}"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if response.returncode != 0:
            raise cls._GitRemoteError(
                response.stderr.strip() or f"exit code {response.returncode}"
            )

        matches = [
            re.findall(cls.GIT_VERSION_TAG_REGEX, line.strip())
            for line in response.stdout.splitlines()
        ]
        # merge match tuples into a full version string
        stringified_matches = [match[0] for match in matches if len(match) == 1]

        if release_tag_regex is not None:
            stringified_matches = cls._filter_tags_by_regex(
                stringified_matches, release_tag_regex
            )
        return stringified_matches

    @classmethod
    def valid_version(cls, value: str) -> bool:
        normalized_value = value.lstrip("vV")
        return bool(normalized_value) and (
            normalized_value[0].isalpha() or normalized_value[0].isdigit()
        )

    @staticmethod
    def _tokenize_natural(value: str) -> tuple[tuple[int, int, str], ...]:
        tokens: list[tuple[int, int, str]] = []
        for part in re.split(r"(\d+)", value):
            if not part:
                continue
            if part.isdigit():
                tokens.append((0, int(part), ""))
            else:
                tokens.append((1, 0, part.lower()))
        return tuple(tokens)

    @classmethod
    def _version_sort_key(
        cls, version: str
    ) -> tuple[
        int,
        tuple[int, ...],
        int,
        tuple[tuple[int, int, str], ...],
        tuple[tuple[int, int, str], ...],
    ]:
        normalized = version.removeprefix("v").removeprefix("V")
        match = cls.SEMVER_TAG_REGEX.match(version)
        if match is not None:
            parts = [int(p) for p in match.group("release").split(".")]
            while parts and parts[-1] == 0:
                parts.pop()
            core = tuple(parts)
            prerelease_str = match.group("hyphen_pre") or match.group("alpha_pre")
            is_stable = 0 if (prerelease_str or cls.is_prerelease_tag(version)) else 1
            prerelease_key: list[tuple[int, int, str]] = []
            if prerelease_str:
                for ident in re.split(r"[._-]", prerelease_str):
                    if not ident:
                        continue
                    if ident.isdigit():
                        prerelease_key.append((0, int(ident), ""))
                    else:
                        prerelease_key.extend(cls._tokenize_natural(ident))
            return (
                1,
                core,
                is_stable,
                tuple(prerelease_key),
                cls._tokenize_natural(normalized),
            )
        is_stable = 0 if cls.is_prerelease_tag(version) else 1
        return (0, (), is_stable, (), cls._tokenize_natural(normalized))

    @classmethod
    def get_latest_git_version_tag(
        cls,
        repo: str,
        release_tag_regex: Optional[str] = None,
        prerelease: bool = False,
    ) -> str:
        all_version_tags = cls.get_version_tags(repo, release_tag_regex)

        valid_versions = [v for v in all_version_tags if cls.valid_version(v)]

        if len(valid_versions) != len(all_version_tags):
            logger.warning(
                "The following release versions were filtered out as invalid: %s",
                str(set(all_version_tags) - set(valid_versions)),
            )

        if not valid_versions:
            raise cls.ReleaseResolverError(
                f"No valid Git version tags found "
                f"for {repo} (tag regex: {release_tag_regex!r})"
            )

        if not prerelease:
            stable_versions = [
                v for v in valid_versions if not cls.is_prerelease_tag(v)
            ]
            if stable_versions:
                valid_versions = stable_versions
            else:
                logger.warning(
                    "No stable Git version tags found for %s (tag regex: %r); falling back to prerelease",
                    repo,
                    release_tag_regex,
                )

        return max(valid_versions, key=cls._version_sort_key)

    @classmethod
    def get_latest_release_tag(
        cls,
        repo: str,
        release_tag_regex: Optional[str] = None,
        prerelease: bool = False,
    ) -> str:
        try:
            with github_urlopen(
                f"https://api.github.com/repos/{repo}/releases"
            ) as response:
                release_dicts = json.loads(response.read())
        except HTTPError as exc:
            if exc.code == 404:
                exc.close()
                raise cls.ReleaseResolverError(
                    f"GitHub repository or releases not found (HTTP 404) for {repo!r}. "
                    "Verify the repository exists, is accessible (or set GITHUB_TOKEN), "
                    "and publishes GitHub Releases."
                ) from exc
            raise

        # Scope to the requested product before selecting its channel.
        candidates = [
            release for release in release_dicts
            if not release.get("draft", False)
            and (
                release_tag_regex is None
                or re.match(release_tag_regex, release["tag_name"])
            )
        ]
        if not candidates:
            raise cls.ReleaseResolverError(
                f"No published release tags found "
                f"for {repo} (tag regex: {release_tag_regex!r})"
            )
        if not prerelease:
            stable_candidates = [
                release for release in candidates
                if not release.get("prerelease", False)
                and not cls.is_prerelease_tag(release["tag_name"])
            ]
            if stable_candidates:
                candidates = stable_candidates
            else:
                logger.warning(
                    "No stable published release tags found for %s (tag regex: %r); falling back to prerelease",
                    repo,
                    release_tag_regex,
                )
        release_tags = [release["tag_name"] for release in candidates]
        return max(release_tags, key=cls._version_sort_key)

    @classmethod
    def _git_exists(cls) -> bool:
        return shutil.which("git") is not None

    @classmethod
    def _release_tag_exists(cls, repo: str, tag: str) -> bool:
        try:
            with github_urlopen(
                f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
            ) as response:
                return not json.loads(response.read()).get("draft", False)
        except HTTPError as e:
            if e.code == 404:
                e.close()
                return False
            raise

    @classmethod
    def resolve(
        cls,
        asked_version: str,
        repo: str,
        release_tag_regex: Optional[str] = None,
        use_github_api: bool = False,
        prerelease: bool = False,
    ) -> str:
        if asked_version == "latest":
            if not use_github_api and cls._git_exists():
                try:
                    return cls.get_latest_git_version_tag(
                        repo, release_tag_regex, prerelease=prerelease
                    )
                except cls._GitRemoteError as exc:
                    logger.debug(
                        "git ls-remote failed for %s (%s); falling back to GitHub Releases API",
                        repo,
                        exc,
                    )
            return cls.get_latest_release_tag(
                repo, release_tag_regex, prerelease=prerelease
            )

        candidates = [asked_version]
        if asked_version.startswith(("v", "V")):
            if len(asked_version) > 1:
                candidates.append(asked_version[1:])
        else:
            candidates.append(f"v{asked_version}")

        versions: list[str] | None = None
        if cls._git_exists() and not use_github_api:
            try:
                versions = cls.get_version_tags(repo, release_tag_regex)
            except cls._GitRemoteError as exc:
                logger.debug(
                    "git ls-remote failed for %s (%s); falling back to GitHub Releases API",
                    repo,
                    exc,
                )

        if versions is not None:
            for candidate in candidates:
                if candidate in versions:
                    return candidate
        else:
            for candidate in candidates:
                if (
                    release_tag_regex is not None
                    and re.match(release_tag_regex, candidate) is None
                ):
                    continue
                if cls._release_tag_exists(repo, candidate):
                    return candidate

        raise cls.ReleaseResolverError(
            f"Could not find a release for asked version: {asked_version} "
            f"in {repo!r} (tag regex: {release_tag_regex!r})"
        )
