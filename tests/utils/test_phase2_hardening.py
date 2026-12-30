import bz2
import email.message
import gzip
import io
import json
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

from nanolayer.installers.gh_release.utils.archive import Archive
from nanolayer.installers.gh_release.utils.compressed_file import (
    BZ2File,
    GZFile,
    ZIPFile,
    get_compressed_file,
)
from nanolayer.utils import http as http_mod
from nanolayer.utils.http import DEFAULT_HTTP_TIMEOUT, urlopen_with_retry


class _DummyResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body
        self.closed = False

    def read(self) -> bytes:
        return self._body

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> "_DummyResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def _make_http_error(
    url: str, code: int, headers: dict[str, str] | None = None
) -> urllib.error.HTTPError:
    msg = email.message.Message()
    for key, value in (headers or {}).items():
        msg[key] = value
    return urllib.error.HTTPError(
        url=url, code=code, msg=f"HTTP {code}", hdrs=msg, fp=io.BytesIO(b"")
    )


def test_urlopen_with_retry_passes_timeout_and_rejects_non_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def _fake_urlopen(req: Any, timeout: float | None = None) -> _DummyResponse:
        captured["req"] = req
        captured["timeout"] = timeout
        return _DummyResponse(b"ok")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)

    with urlopen_with_retry("https://example.com/file") as resp:
        assert resp.read() == b"ok"
    assert captured["timeout"] == DEFAULT_HTTP_TIMEOUT

    with pytest.raises(ValueError, match="only http/https links are permitted"):
        urlopen_with_retry("file:///etc/passwd")


def test_urlopen_with_retry_retries_transient_errors_and_not_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    sleeps: list[float] = []

    def _fake_urlopen(req: Any, timeout: float | None = None) -> _DummyResponse:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise _make_http_error("https://example.com/a", 429, {"Retry-After": "0"})
        if attempts == 2:
            raise urllib.error.URLError("temporary dns failure")
        return _DummyResponse(b"recovered")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(http_mod.time, "sleep", sleeps.append)

    with urlopen_with_retry(
        "https://example.com/a", max_retries=3, backoff_seconds=0.1
    ) as resp:
        assert resp.read() == b"recovered"
    assert attempts == 3
    assert len(sleeps) == 2

    not_found_attempts = 0

    def _fake_404(req: Any, timeout: float | None = None) -> _DummyResponse:
        nonlocal not_found_attempts
        not_found_attempts += 1
        raise _make_http_error("https://example.com/missing", 404)

    monkeypatch.setattr(urllib.request, "urlopen", _fake_404)
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urlopen_with_retry("https://example.com/missing", max_retries=3)
    assert exc_info.value.code == 404
    assert not_found_attempts == 1


def test_urlopen_with_retry_retries_403_only_with_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secondary_attempts = 0
    sleeps: list[float] = []

    def _fake_secondary_rate_limit(
        req: Any, timeout: float | None = None
    ) -> _DummyResponse:
        nonlocal secondary_attempts
        secondary_attempts += 1
        if secondary_attempts == 1:
            raise _make_http_error(
                "https://api.github.com/repos/org/repo/releases",
                403,
                {"Retry-After": "0"},
            )
        return _DummyResponse(b"ok-after-403")

    monkeypatch.setattr(urllib.request, "urlopen", _fake_secondary_rate_limit)
    monkeypatch.setattr(http_mod.time, "sleep", sleeps.append)

    with urlopen_with_retry(
        "https://api.github.com/repos/org/repo/releases",
        max_retries=2,
        backoff_seconds=0.1,
    ) as resp:
        assert resp.read() == b"ok-after-403"
    assert secondary_attempts == 2
    assert len(sleeps) == 1

    plain_403_attempts = 0

    def _fake_plain_403(req: Any, timeout: float | None = None) -> _DummyResponse:
        nonlocal plain_403_attempts
        plain_403_attempts += 1
        raise _make_http_error("https://api.github.com/repos/org/private", 403)

    monkeypatch.setattr(urllib.request, "urlopen", _fake_plain_403)
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urlopen_with_retry("https://api.github.com/repos/org/private", max_retries=2)
    assert exc_info.value.code == 403
    assert plain_403_attempts == 1


def test_retry_delay_parses_http_date_and_caps_duration() -> None:
    import email.utils
    from datetime import datetime, timedelta, timezone

    future_date = email.utils.format_datetime(
        datetime.now(timezone.utc) + timedelta(seconds=60), usegmt=True
    )
    future_err = _make_http_error(
        "https://api.github.com/rate_limit", 429, {"Retry-After": future_date}
    )
    assert http_mod._retry_delay(0, 0.5, future_err) == http_mod.MAX_RETRY_AFTER_SECONDS
    future_err.close()

    past_date = email.utils.format_datetime(
        datetime.now(timezone.utc) - timedelta(seconds=5), usegmt=True
    )
    past_err = _make_http_error(
        "https://api.github.com/rate_limit", 429, {"Retry-After": past_date}
    )
    assert http_mod._retry_delay(2, 0.5, past_err) == 0.0
    past_err.close()


def test_archive_extract_blocks_zip_slip_and_extracts_safe_archives(
    tmp_path: Path,
) -> None:
    unsafe_zip = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe_zip, "w") as zf:
        zf.writestr("../escape.txt", "bad")

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    with Archive(str(unsafe_zip)) as archive:
        assert isinstance(archive, Archive)
        with pytest.raises(ValueError, match="Unsafe zip archive member path"):
            archive.extractall(str(out_dir))
        with pytest.raises(ValueError, match="Unsafe zip archive member path"):
            archive.extract("../escape.txt", str(out_dir))

    safe_zip = tmp_path / "safe.zip"
    with zipfile.ZipFile(safe_zip, "w") as zf:
        zf.writestr("bin/tool", "#!/bin/sh\necho ok\n")

    safe_out = tmp_path / "safe_out"
    safe_out.mkdir()
    with Archive(str(safe_zip)) as archive:
        archive.extractall(str(safe_out))
    assert (safe_out / "bin" / "tool").is_file()

    safe_tar = tmp_path / "safe.tar.gz"
    with tarfile.open(safe_tar, "w:gz") as tf:
        payload = b"hello tar"
        info = tarfile.TarInfo(name="dir/file.txt")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    tar_out = tmp_path / "tar_out"
    tar_out.mkdir()
    with Archive(str(safe_tar)) as archive:
        archive.extractall(str(tar_out))
    assert (tar_out / "dir" / "file.txt").read_bytes() == b"hello tar"


def test_compressed_file_magic_detection(tmp_path: Path) -> None:
    gz_path = tmp_path / "sample.gz"
    gz_path.write_bytes(gzip.compress(b"gzip-payload"))
    cf_gz = get_compressed_file(gz_path)
    assert isinstance(cf_gz, GZFile)
    with cf_gz:
        assert cf_gz.accessor.read() == b"gzip-payload"

    bz2_path = tmp_path / "sample.bz2"
    bz2_path.write_bytes(bz2.compress(b"bz2-payload"))
    cf_bz2 = get_compressed_file(bz2_path)
    assert isinstance(cf_bz2, BZ2File)
    with cf_bz2:
        assert cf_bz2.accessor.read() == b"bz2-payload"

    zip_path = tmp_path / "sample.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("a.txt", "zip-payload")
    cf_zip = get_compressed_file(zip_path)
    assert isinstance(cf_zip, ZIPFile)
    with cf_zip:
        assert cf_zip.file_type == "zip"

    plain_path = tmp_path / "plain.bin"
    plain_path.write_bytes(b"\x7fELFnot-compressed")
    assert get_compressed_file(plain_path) is None


def test_oci_registry_only_refreshes_token_on_401_and_closes_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("pydantic")
    from nanolayer.utils import oci_registry as oci_mod
    from nanolayer.utils.oci_registry import OCIRegistry

    def _fail_404(req: Any, **kwargs: Any) -> _DummyResponse:
        raise _make_http_error(req.full_url, 404)

    monkeypatch.setattr(oci_mod, "urlopen_with_retry", _fail_404)
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        OCIRegistry._attempt_request("https://ghcr.io/v2/org/repo/manifests/latest")
    assert exc_info.value.code == 404

    responses: list[_DummyResponse] = []
    call_count = 0

    def _auth_flow(req_or_url: Any, **kwargs: Any) -> _DummyResponse:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise _make_http_error(
                req_or_url.full_url,
                401,
                {
                    "WWW-Authenticate": (
                        'Bearer realm="https://ghcr.io/token",'
                        'service="ghcr.io",'
                        'scope="repository:org/repo:pull"'
                    )
                },
            )
        if call_count == 2:
            resp = _DummyResponse(json.dumps({"token": "tok123"}).encode())
            responses.append(resp)
            return resp
        assert req_or_url.get_header("Authorization") == "Bearer tok123"
        resp = _DummyResponse(json.dumps({"layers": []}).encode())
        responses.append(resp)
        return resp

    monkeypatch.setattr(oci_mod, "urlopen_with_retry", _auth_flow)
    accept_before = dict(OCIRegistry.ACCEPT_HEADER)
    manifest = OCIRegistry.get_manifest("ghcr.io/org/repo:latest")
    assert manifest == {"layers": []}
    assert OCIRegistry.ACCEPT_HEADER == accept_before
    assert len(responses) == 2
    assert all(r.closed for r in responses)
