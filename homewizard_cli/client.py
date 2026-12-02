"""Async HTTP client for P1 Meter API."""

import asyncio
import contextlib
import json
import logging
import math
import os
from typing import Any, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .errors import (
    DeviceNotFoundError,
    HttpError,
    ParseError,
    TimeoutError,
)
from .models.measurement import MAX_METER_MAGNITUDE

log = logging.getLogger(__name__)

_MAX_BACKOFF = 8.0

T = TypeVar("T", bound=BaseModel)


def _unreachable(host: str, request: str, error: Exception) -> DeviceNotFoundError:
    """Wrap a transport failure so it names the meter and the request (exit 2)."""
    return DeviceNotFoundError(
        f"Cannot reach the P1 meter at {host}",
        f"{request} failed: {error}. Check --host and that the meter is on the "
        "network.",
    )


def _drop_unreportable_values(payload: dict[str, Any]) -> bool:
    """Remove values no meter can report; True when anything went."""
    dropped = False
    for key, value in list(payload.items()):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if isinstance(value, float) and not math.isfinite(value):
            payload.pop(key)
            dropped = True
        elif isinstance(value, int) and abs(value) > MAX_METER_MAGNITUDE:
            payload.pop(key)
            dropped = True
    return dropped


def _first_error_message(error: ValidationError) -> str:
    """Name the field that failed and what was wrong with it."""
    errors = error.errors()
    if not errors:
        return str(error)
    first = errors[0]
    where = ".".join(str(part) for part in first.get("loc", ()))
    message = first.get("msg", str(error))
    return f"{where}: {message}" if where else message


def parse_response(text: str, model: Type[T], request: str) -> T:
    """Parse a device response into *model*, or raise ParseError (exit 5)."""
    try:
        return model.model_validate_json(text)
    except ValidationError as e:
        # One number the meter cannot have measured must not blank the whole
        # reading: drop it and parse again, so no writer ever sees an infinity
        # (issue #67). A genuinely broken body still fails below.
        try:
            # The stdlib parser keeps an out-of-range number as an infinity, so
            # this recovery can find and drop it; the fast parser refuses the
            # whole document instead.
            payload = json.loads(text)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and _drop_unreportable_values(payload):
            try:
                parsed = model.model_validate(payload)
            except ValidationError as retry_error:
                # The repaired body still fails, so this is the error worth
                # reporting: the first one named a field that was dropped (#83).
                raise ParseError(
                    f"Could not parse the response to {request}: "
                    f"{_first_error_message(retry_error)}"
                ) from retry_error
            log.warning("Ignoring a value the meter cannot report in %s", request)
            return parsed
        raise ParseError(
            f"Could not parse the response to {request}: {_first_error_message(e)}"
        ) from e


def _proxy_excluded(host: str) -> bool:
    no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    return any(
        host == excluded.strip() for excluded in no_proxy.split(",") if excluded.strip()
    )


def _get_proxy_url(
    explicit_proxy: str | None = None,
    host: str | None = None,
    scheme: str = "http",
) -> str | None:
    """Resolve the proxy URL for a request.

    ``explicit_proxy`` wins. Otherwise env vars are consulted; for HTTPS
    traffic HTTPS_PROXY/https_proxy are preferred, for HTTP traffic
    HTTP_PROXY/http_proxy first (MED-2). NO_PROXY exact-match is honored.
    """
    if explicit_proxy:
        return explicit_proxy
    if host and _proxy_excluded(host):
        return None
    if scheme == "https":
        return (
            os.environ.get("HTTPS_PROXY")
            or os.environ.get("https_proxy")
            or os.environ.get("HTTP_PROXY")
            or os.environ.get("http_proxy")
        )
    return (
        os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
    )


class P1Client:
    """Async HTTP client for HomeWizard P1 Meter."""

    def __init__(self, host: str, timeout: float = 3.0, proxy: str | None = None):
        self.host = host
        self.timeout = timeout
        proxy_url = _get_proxy_url(proxy, host)
        if proxy_url:
            self._client = httpx.AsyncClient(
                base_url=f"http://{host}",
                timeout=httpx.Timeout(timeout),
                limits=httpx.Limits(keepalive_expiry=30.0),
                proxy=proxy_url,
            )
        else:
            self._client = httpx.AsyncClient(
                base_url=f"http://{host}",
                timeout=httpx.Timeout(timeout),
                limits=httpx.Limits(keepalive_expiry=30.0),
            )
        self._retries = 3
        self._backoff_base = 1.0

    def _url(self, path: str) -> str:
        """Absolute URL for *path*, so an error can name what it asked for."""
        return str(self._client.base_url.join(path))

    async def get(self, path: str) -> str:
        request = f"GET {self._url(path)}"
        last_error: Exception = TimeoutError(self.timeout, request)
        for attempt in range(self._retries):
            try:
                resp = await self._client.get(path)
                resp.raise_for_status()
                return resp.text
            except httpx.TimeoutException:
                last_error = TimeoutError(self.timeout, request)
                if attempt < self._retries - 1:
                    await asyncio.sleep(
                        min(self._backoff_base * (2**attempt), _MAX_BACKOFF)
                    )
                    continue
            except httpx.HTTPStatusError as e:
                if e.response.status_code >= 500 and attempt < self._retries - 1:
                    await asyncio.sleep(
                        min(self._backoff_base * (2**attempt), _MAX_BACKOFF)
                    )
                    continue
                raise HttpError(e.response.status_code, str(e.request.url)) from e
            except httpx.RequestError as e:
                raise _unreachable(self.host, request, e) from e
        raise last_error

    async def get_json(self, path: str, model: Type[T]) -> T:
        """GET request returning parsed Pydantic model."""
        text = await self.get(path)
        return parse_response(text, model, f"GET {self._url(path)}")

    async def get_json_v2(self, path: str, model: Type[T]) -> T:
        """Alias for get_json — same interface as P1ClientV2.get_json_v2."""
        return await self.get_json(path, model)

    async def put_json(self, path: str, data: dict) -> dict:
        """PUT request with JSON body, sent exactly once.

        A write is not idempotent: the device may apply it and then lose the
        reply, so retrying would blink the LED or store the state twice.
        """
        request = f"PUT {self._url(path)}"
        try:
            resp = await self._client.put(path, json=data)
            resp.raise_for_status()
            return resp.json()
        except httpx.TimeoutException as e:
            raise TimeoutError(self.timeout, request) from e
        except httpx.HTTPStatusError as e:
            raise HttpError(e.response.status_code, str(e.request.url)) from e
        except httpx.RequestError as e:
            raise _unreachable(self.host, request, e) from e

    async def close(self):
        """Close the HTTP client."""
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        with contextlib.suppress(Exception):
            await self.close()
