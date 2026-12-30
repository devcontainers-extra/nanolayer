import http.client
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path

from nanolayer.utils.http import DEFAULT_HTTP_TIMEOUT, urlopen_with_retry

logger = logging.getLogger(__name__)
_unauthenticated_warning_emitted = False

GITHUB_TOKEN_ENV_VARS = ("GITHUB_TOKEN", "GH_TOKEN")
GITHUB_TOKEN_SECRET_PATHS = (
    "/run/secrets/GITHUB_TOKEN",
    "/run/secrets/GH_TOKEN",
    "/run/secrets/github_token",
)


def resolve_github_token() -> str | None:
    for env_name in GITHUB_TOKEN_ENV_VARS:
        value = os.environ.get(env_name, "").strip()
        if value:
            return value

    for secret_file in GITHUB_TOKEN_SECRET_PATHS:
        secret_path = Path(secret_file)
        try:
            if secret_path.is_file():
                value = secret_path.read_text(encoding="utf-8").strip()
                if value:
                    return value
        except OSError:
            continue

    return None


def get_github_headers(
    extra_headers: dict[str, str] | None = None,
    include_auth: bool = True,
) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "nanolayer",
    }
    if include_auth:
        token = resolve_github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    return headers


def _warn_if_unauthenticated(headers: dict[str, str]) -> None:
    global _unauthenticated_warning_emitted
    if "Authorization" not in headers and not _unauthenticated_warning_emitted:
        _unauthenticated_warning_emitted = True
        logger.warning(
            "Making unauthenticated GitHub API requests; set GITHUB_TOKEN or GH_TOKEN "
            "to avoid low rate limits (60 requests/hour)."
        )


def _log_if_rate_limited(
    exc: urllib.error.HTTPError, url: str, authenticated: bool
) -> None:
    if exc.code not in (403, 429):
        return
    headers = exc.headers
    is_rate_limit = exc.code == 429 or (
        headers is not None
        and (
            headers.get("X-RateLimit-Remaining") == "0"
            or headers.get("Retry-After") is not None
        )
    )
    if is_rate_limit:
        hint = (
            "Wait and retry or use a token with higher quota."
            if authenticated
            else "Set GITHUB_TOKEN or GH_TOKEN to increase the GitHub API rate limit."
        )
        logger.warning("GitHub API rate limit hit (HTTP %s) for %s. %s", exc.code, url, hint)


def github_urlopen(
    url: str,
    extra_headers: dict[str, str] | None = None,
    *,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> http.client.HTTPResponse:
    headers = get_github_headers(extra_headers, include_auth=True)
    _warn_if_unauthenticated(headers)
    request = urllib.request.Request(url=url, headers=headers)
    try:
        return urlopen_with_retry(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and "Authorization" in headers:
            exc.close()
            logger.warning(
                "GitHub token rejected (HTTP 401) for %s; retrying without authentication.",
                url,
            )
            fallback_headers = get_github_headers(extra_headers, include_auth=False)
            fallback_req = urllib.request.Request(url=url, headers=fallback_headers)
            try:
                return urlopen_with_retry(fallback_req, timeout=timeout)
            except urllib.error.HTTPError as fallback_exc:
                _log_if_rate_limited(fallback_exc, url, authenticated=False)
                raise
        _log_if_rate_limited(exc, url, authenticated="Authorization" in headers)
        raise
