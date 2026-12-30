import json
from importlib.metadata import version

from nanolayer.utils.github import github_urlopen

OWN_REPO = "devcontainers-extra/nanolayer"
OWN_PACKAGE = "nanolayer"


def _resolve_package_version(package: str) -> str:
    return version(package)


def _get_latest_release(repo: str) -> str:
    with github_urlopen(
        f"https://api.github.com/repos/{repo}/releases/latest"
    ) as response:
        response_json = json.loads(response.read())
    return str(response_json.get("tag_name") or response_json["name"])


def _get_github_tags(repo: str) -> list[str]:
    with github_urlopen(f"https://api.github.com/repos/{repo}/tags") as response:
        return [tag["name"] for tag in json.loads(response.read())]


def resolve_own_package_version() -> str:
    return _resolve_package_version(OWN_PACKAGE)


def resolve_own_release_version() -> str:
    package_version = _resolve_package_version(OWN_PACKAGE)
    tags = _get_github_tags(OWN_REPO)
    if f"v{package_version}" in tags:
        return f"v{package_version}"

    return _get_latest_release(OWN_REPO)