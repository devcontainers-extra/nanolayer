import email.utils
import http.client
import logging
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_HTTP_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_SECONDS = 0.5
MAX_RETRY_AFTER_SECONDS = 5.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _is_retryable_http_error(exc: urllib.error.HTTPError) -> bool:
    if exc.code in RETRYABLE_STATUS_CODES:
        return True
    if exc.code == 403 and exc.headers is not None:
        # GitHub secondary rate limits return HTTP 403 with Retry-After.
        return exc.headers.get("Retry-After") is not None
    return False


def _retry_delay(
    attempt: int,
    backoff_seconds: float,
    exc: Exception | None = None,
) -> float:
    if isinstance(exc, urllib.error.HTTPError) and exc.headers is not None:
        retry_after = exc.headers.get("Retry-After")
        if retry_after is not None:
            try:
                parsed = float(retry_after)
                if math.isfinite(parsed) and parsed >= 0:
                    return min(parsed, MAX_RETRY_AFTER_SECONDS)
            except ValueError:
                try:
                    dt = email.utils.parsedate_to_datetime(retry_after)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    delta = (dt - datetime.now(timezone.utc)).total_seconds()
                    return min(max(delta, 0.0), MAX_RETRY_AFTER_SECONDS)
                except (TypeError, ValueError, OverflowError):
                    pass
    return backoff_seconds * (2**attempt)


def urlopen_with_retry(
    url_or_request: str | urllib.request.Request,
    *,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> http.client.HTTPResponse:
    url = (
        url_or_request.full_url
        if isinstance(url_or_request, urllib.request.Request)
        else url_or_request
    )
    if not url.startswith(("http://", "https://")):
        raise ValueError("only http/https links are permitted")

    for attempt in range(max_retries + 1):
        try:
            return urllib.request.urlopen(url_or_request, timeout=timeout)  # nosec
        except urllib.error.HTTPError as exc:
            if not _is_retryable_http_error(exc) or attempt == max_retries:
                raise
            delay = _retry_delay(attempt, backoff_seconds, exc)
            exc.close()
            logger.warning(
                "HTTP %s from %s (attempt %d/%d); retrying in %.2fs",
                exc.code,
                url,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            time.sleep(delay)
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
        ) as exc:
            if attempt == max_retries:
                raise
            delay = _retry_delay(attempt, backoff_seconds)
            logger.warning(
                "Network error for %s (%s, attempt %d/%d); retrying in %.2fs",
                url,
                exc,
                attempt + 1,
                max_retries + 1,
                delay,
            )
            time.sleep(delay)

    raise AssertionError("unreachable")
