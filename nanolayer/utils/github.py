import os
import urllib.request
from typing import Optional


def get_github_headers(extra_headers: Optional[dict[str, str]] = None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "nanolayer",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    return headers


def github_urlopen(url: str, extra_headers: Optional[dict[str, str]] = None):
    request = urllib.request.Request(url=url, headers=get_github_headers(extra_headers))
    return urllib.request.urlopen(request)  # nosec