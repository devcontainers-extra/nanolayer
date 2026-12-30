import io
import json
import urllib.error
import urllib.request
from http.client import HTTPMessage
from typing import Any

import pytest

import nanolayer.utils.github as github_mod
from nanolayer.utils.github import github_urlopen


class _StaticResponse:
    status = 200

    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def close(self) -> None:
        pass

    def __enter__(self) -> "_StaticResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def test_github_urlopen_falls_back_unauthenticated_on_401(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_bad_token")
    seen_auth_headers: list[str | None] = []
    seen_custom_headers: list[str | None] = []
    err_fp = io.BytesIO(b'{"message": "Bad credentials"}')

    def fake_urlopen_with_retry(
        url_or_request: str | urllib.request.Request,
        *,
        timeout: float = 30.0,
    ) -> Any:
        assert isinstance(url_or_request, urllib.request.Request)
        assert timeout == 12.5
        seen_auth_headers.append(url_or_request.get_header("Authorization"))
        seen_custom_headers.append(url_or_request.get_header("X-custom"))
        if len(seen_auth_headers) == 1:
            raise urllib.error.HTTPError(
                url_or_request.full_url,
                401,
                "Unauthorized",
                HTTPMessage(),
                err_fp,
            )
        return _StaticResponse(b'{"ok": true}')

    monkeypatch.setattr(github_mod, "urlopen_with_retry", fake_urlopen_with_retry)

    with caplog.at_level("WARNING", logger="nanolayer.utils.github"):
        with github_urlopen(
            "https://api.github.com/rate_limit",
            extra_headers={"X-Custom": "keep-me"},
            timeout=12.5,
        ) as resp:
            assert json.loads(resp.read().decode("utf-8")) == {"ok": True}

    assert err_fp.closed is True
    assert seen_auth_headers == ["Bearer ghp_bad_token", None]
    assert seen_custom_headers == ["keep-me", "keep-me"]
    assert any("HTTP 401" in rec.message for rec in caplog.records)


def test_github_urlopen_reraises_401_when_unauthenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(github_mod, "GITHUB_TOKEN_SECRET_PATHS", ())
    calls = 0

    def fake_urlopen_with_retry(
        url_or_request: str | urllib.request.Request,
        **_kwargs: Any,
    ) -> Any:
        nonlocal calls
        calls += 1
        req_url = (
            url_or_request
            if isinstance(url_or_request, str)
            else url_or_request.full_url
        )
        raise urllib.error.HTTPError(
            req_url, 401, "Unauthorized", HTTPMessage(), io.BytesIO(b"")
        )

    monkeypatch.setattr(github_mod, "urlopen_with_retry", fake_urlopen_with_retry)

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        github_urlopen("https://api.github.com/user")

    assert exc_info.value.code == 401
    exc_info.value.close()
    assert calls == 1


def test_github_urlopen_warns_once_when_unauthenticated_and_logs_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(github_mod, "GITHUB_TOKEN_SECRET_PATHS", ())
    monkeypatch.setattr(github_mod, "_unauthenticated_warning_emitted", False)

    calls = 0

    def fake_urlopen_with_retry(
        url_or_request: str | urllib.request.Request,
        **_kwargs: Any,
    ) -> Any:
        nonlocal calls
        calls += 1
        if calls <= 2:
            return _StaticResponse(b'{"ok": true}')
        headers = HTTPMessage()
        headers["X-RateLimit-Remaining"] = "0"
        req_url = (
            url_or_request
            if isinstance(url_or_request, str)
            else url_or_request.full_url
        )
        raise urllib.error.HTTPError(
            req_url, 403, "rate limit exceeded", headers, io.BytesIO(b"")
        )

    monkeypatch.setattr(github_mod, "urlopen_with_retry", fake_urlopen_with_retry)

    with caplog.at_level("WARNING", logger="nanolayer.utils.github"):
        with github_urlopen("https://api.github.com/rate_limit") as r1:
            assert r1.read() == b'{"ok": true}'
        with github_urlopen("https://api.github.com/rate_limit") as r2:
            assert r2.read() == b'{"ok": true}'
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            github_urlopen("https://api.github.com/repos/org/repo/releases")
        exc_info.value.close()

    unauth_warnings = [
        rec.message
        for rec in caplog.records
        if "unauthenticated GitHub API requests" in rec.message
    ]
    rate_limit_warnings = [
        rec.message
        for rec in caplog.records
        if "GitHub API rate limit hit" in rec.message
    ]
    assert len(unauth_warnings) == 1
    assert len(rate_limit_warnings) == 1


@pytest.mark.integration
def test_github_urlopen_live_401_fallback_against_github_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_invalid_nanolayer_401_fallback_token")
    monkeypatch.delenv("GH_TOKEN", raising=False)

    with github_urlopen("https://api.github.com/rate_limit") as response:
        assert response.status == 200
        payload = json.loads(response.read().decode("utf-8"))

    assert "resources" in payload
