import json
import logging
import re
import shutil
from typing import Optional

import invoke
from nanolayer.utils.invoker_patch import apply_invoke_bytes_to_read_patch
apply_invoke_bytes_to_read_patch()

from natsort import natsorted

from nanolayer.utils.github import github_urlopen

logger = logging.getLogger(__name__)


class ReleaseResolver:
    class ReleaseResolverError(Exception):
        pass

    GIT_VERSION_TAG_REGEX = r"(?:tags\/)([0-9A-Za-z\-\_|.]+)\\?$"

    @classmethod
    def _filter_tags_by_regex(cls, tags: list[str], regex: str) -> list[str]:
        return [tag for tag in tags if re.match(regex, tag) is not None]

    @classmethod
    def get_version_tags(
        cls, repo: str, release_tag_regex: Optional[str] = None
    ) -> list[str]:
        apply_invoke_bytes_to_read_patch()
        response = invoke.run(
            f"GIT_TERMINAL_PROMPT=0 git ls-remote --tags https://github.com/{repo}",
            pty=True,
            hide=True,
            warn=True,
        )
        if response and response.ok:
            matches = [
                re.findall(cls.GIT_VERSION_TAG_REGEX, line.strip())
                for line in response.stdout.split("\n")
            ]
            # merge match tuples into a full version string
            stringified_matches = [match[0] for match in matches if len(match) == 1]

            if release_tag_regex is not None:
                stringified_matches = cls._filter_tags_by_regex(
                    stringified_matches, release_tag_regex
                )
            return stringified_matches
        return []

    @classmethod
    def valid_version(cls, value: str) -> bool:
        normalized_value = value.lstrip("v")
        return bool(normalized_value) and (
            normalized_value[0].isalpha() or normalized_value[0].isdigit()
        )

    @staticmethod
    def _version_sort_key(version: str) -> str:
        return version.removeprefix("v").removeprefix("V")
    
    @classmethod
    def get_latest_git_version_tag(
        cls, repo: str, release_tag_regex: Optional[str] = None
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
                f"No valid git version tags found for repo: {repo}"
            )

        return str(natsorted(valid_versions, key=cls._version_sort_key)[-1])
    
    @classmethod
    def get_latest_release_tag(
        cls, repo: str, release_tag_regex: Optional[str] = None
    ) -> str:
        with github_urlopen(
            f"https://api.github.com/repos/{repo}/releases"
        ) as response:
            release_dicts = json.loads(response.read())
        release_tags = [release_dict["tag_name"] for release_dict in release_dicts]
        if release_tag_regex is not None:
            release_tags = cls._filter_tags_by_regex(release_tags, release_tag_regex)
        if not release_tags:
            raise cls.ReleaseResolverError(
                f"No release tags found for repo: {repo}"
            )
        return str(natsorted(release_tags, key=cls._version_sort_key)[-1])

    @classmethod
    def _git_exists(cls) -> bool:
        return shutil.which("git") is not None

    @classmethod
    def resolve(
        cls,
        asked_version: str,
        repo: str,
        release_tag_regex: Optional[str] = None,
        use_github_api: bool = False,
    ) -> str:
        if asked_version == "latest":
            if use_github_api or not cls._git_exists():
                return cls.get_latest_release_tag(repo, release_tag_regex)
            return cls.get_latest_git_version_tag(repo, release_tag_regex)

        versions = cls.get_version_tags(repo, release_tag_regex)
        if asked_version in versions:
            return asked_version
        if f"v{asked_version}" in versions:
            return f"v{asked_version}"

        raise cls.ReleaseResolverError(
            f"Could not find a release for asked version: {asked_version}"
        )