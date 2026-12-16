"""Bounded JSON requests and credential-free provider errors."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import os
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(Exception):
    def __init__(self, provider, operation, code, status=None, retry_after=None):
        self.provider = provider
        self.operation = operation
        self.code = code
        self.status = status
        self.retry_after = retry_after
        super().__init__(f"{provider} {operation}: {code}")

    def as_dict(self):
        return dict(provider=self.provider, operation=self.operation, code=self.code,
                    status=self.status, retry_after_seconds=self.retry_after)


class RequestBudget:
    """Count HTTP attempts across providers, including retries and failures."""

    def __init__(self, total=0, *, nlr=0, ors=0):
        if any(type(limit) is not int or not 0 <= limit <= 100 for limit in (total, nlr, ors)):
            raise ValueError("Request budgets must be integers from 0 to 100")
        self._total = total
        self._limits = {"AFDC/NLR": nlr, "HeiGIT/ORS": ors}
        self._counts = dict.fromkeys(self._limits, 0)
        self._lock = Lock()

    def take(self, provider, operation):
        with self._lock:
            if (sum(self._counts.values()) >= self._total
                    or self._counts[provider] >= self._limits[provider]):
                raise ProviderError(provider, operation, "request_budget_exhausted")
            self._counts[provider] += 1

    def counts(self):
        with self._lock:
            return {**self._counts, "total": sum(self._counts.values())}


def api_key(name):
    """Read only the requested variable. Environment values take precedence."""
    if name in os.environ:
        return os.environ[name].strip()
    try:
        lines = (Path(__file__).resolve().parents[1] / ".env").read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return ""
    for line in lines:
        key, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and key.strip() == name:
            return value.strip().strip("\"'")
    return ""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def retry_delay(value):
    if not value:
        return None
    try:
        if value.isascii() and value.isdecimal() and len(value) <= 12:
            return int(value)
        target = parsedate_to_datetime(value)
        return max(0, (target - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


@dataclass(frozen=True)
class Source:
    provider: str
    fetched_at: str
    cache_hit: bool = False


class JsonClient:
    def __init__(self, provider, root, header, key, *, timeout=10, attempts=3,
                 cache_seconds=0, opener=None, wait=sleep, clock=monotonic):
        if not 0 < timeout <= 60 or type(attempts) is not int or not 1 <= attempts <= 5:
            raise ValueError("Invalid provider timeout or attempt limit")
        self.provider = provider
        self.root = root
        self.header = header
        self._key = key
        self.timeout = timeout
        self.attempts = attempts
        self.request_count = 0
        self.cache_seconds = cache_seconds
        self._cache = OrderedDict()
        self._lock = Lock()
        self.opener = opener if opener is not None else build_opener(NoRedirect()).open
        self.wait = wait
        self.clock = clock

    def request(self, operation, path, parse, *, query=None, form=None, payload=None,
                accept="application/json", cache=True, budget=None):
        def error(code, **kwargs):
            return ProviderError(self.provider, operation, code, **kwargs)

        if not self._key or any(ord(char) < 33 or ord(char) > 126 for char in self._key):
            raise error("missing_or_invalid_credentials")
        url = self.root + path + ("?" + urlencode(query) if query else "")
        body = urlencode(form).encode() if form is not None else None
        headers = {self.header: self._key, "Accept": accept}
        if payload is not None:
            body = json.dumps(payload, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        elif form is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        cache_key = (url, body, accept) if cache and self.cache_seconds else None
        if cache_key is not None:
            with self._lock:
                entry = self._cache.pop(cache_key, None)
                if entry and self.clock() < entry[0]:
                    self._cache[cache_key] = entry
                else:
                    entry = None
            if entry:
                return parse(json.loads(entry[1])), Source(self.provider, entry[2], True)
        request = Request(url, data=body, headers=headers)
        for attempt in range(self.attempts):
            if budget is not None:
                budget.take(self.provider, operation)
            with self._lock:
                self.request_count += 1
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
            except HTTPError as exc:
                status = exc.code
                delay = retry_delay(exc.headers.get("Retry-After")) if exc.headers else None
                exc.close()
                codes = {401: "authentication", 403: "authentication", 404: "not_found",
                         408: "timeout", 429: "rate_limited"}
                code = codes.get(status, "upstream_unavailable" if status >= 500 else "http_error")
                failure = error(code, status=status, retry_after=delay)
                retry = status in (408, 429, 500, 502, 503, 504)
            except (OSError, HTTPException) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                failure = error("timeout" if isinstance(reason, TimeoutError) else "network_error")
                retry = True
            else:
                fetched_at = datetime.now(timezone.utc).isoformat()
                try:
                    decoded = json.loads(raw)
                    if (len(raw) > 8 * 1024 * 1024 or not isinstance(decoded, dict)
                            or self._key in json.dumps(decoded, ensure_ascii=False)):
                        raise ValueError
                    result = parse(decoded)
                except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError):
                    pass
                else:
                    if cache_key is not None:
                        with self._lock:
                            self._cache[cache_key] = (self.clock() + self.cache_seconds, raw, fetched_at)
                            self._cache.move_to_end(cache_key)
                            if len(self._cache) > 128:
                                self._cache.popitem(last=False)
                    return result, Source(self.provider, fetched_at)
                raise error("malformed_response")
            delay = failure.retry_after if failure.retry_after is not None else 0.5 * 2 ** attempt
            if not retry or attempt + 1 == self.attempts or delay > 5:
                raise failure
            self.wait(delay)
