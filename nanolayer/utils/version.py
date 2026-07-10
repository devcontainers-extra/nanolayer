import json
import os
import urllib
import urllib.request
from importlib.metadata import version
from typing import List, Optional

OWN_REPO = "devcontainers-contrib/nanolayer"
OWN_PACKAGE = "nanolayer"


def _resolve_package_version(package: str) -> str:
    return version(package)


def _get_latest_release(repo: str) -> str:
    headers = {}
    github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers=headers)
    response = urllib.request.urlopen(request)  # nosec
    response_json = json.loads(response.read())
    resolved_version = response_json["name"]
    return resolved_version


def _get_github_tags(repo: str) -> List[str]:
    headers = {}
    github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/tags", headers=headers)
    response = urllib.request.urlopen(request)  # nosec
    return [tag["name"] for tag in json.loads(response.read())]


def resolve_own_package_version() -> str:
    return _resolve_package_version(OWN_PACKAGE)


def resolve_own_release_version() -> str:
    package_version = _resolve_package_version(OWN_PACKAGE)
    tags = _get_github_tags(OWN_REPO)
    if package_version is not None:
        if f"v{package_version}" in tags:
            return f"v{package_version}"

    return _get_latest_release(OWN_REPO)
