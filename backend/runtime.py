"""Application configuration, local serving and bounded worker execution."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
import os
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from anyio import fail_after

from serving.catalog import DEFAULT_ROOT
from serving.engine import AnalyticalService
from serving.snapshot import ServingError
from transport.http import ProviderError, RequestBudget, api_key
from transport.nlr import NlrClient
from transport.ors import OrsClient
from transport.transportation import TransportationService

LOG = logging.getLogger("chargeiq.api")


class ApiError(Exception):
    def __init__(self, status, code, message, *, dataset=None, details=None):
        self.status = status
        self.code = code
        self.message = message
        self.dataset = dataset
        self.details = details


@dataclass(frozen=True)
class Settings:
    snapshot_root: Path = DEFAULT_ROOT
    reports_root: Path = DEFAULT_ROOT.parent
    providers_enabled: bool = False
    cors_origins: tuple[str, ...] = ()
    body_bytes: int = 64 * 1024
    body_seconds: float = 5
    work_seconds: float = 15
    workers: int = 4
    waiting_slots: int = 16
    wait_seconds: float = .75

    def __post_init__(self):
        for origin in self.cors_origins:
            parts = urlsplit(origin)
            if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.path
                    or parts.query or parts.fragment or parts.username is not None
                    or any(char.isspace() for char in origin) or "*" in origin):
                raise ValueError("CORS entries must be explicit HTTP(S) origins.")

    @classmethod
    def from_env(cls):
        return cls(
            snapshot_root=Path(os.getenv("CHARGEIQ_SNAPSHOT_ROOT", str(DEFAULT_ROOT))),
            reports_root=Path(os.getenv("CHARGEIQ_REPORTS_ROOT", str(DEFAULT_ROOT.parent))),
            providers_enabled=os.getenv("CHARGEIQ_ENABLE_PROVIDERS", "").lower() in {"1", "true"},
            cors_origins=tuple(value.strip() for value in os.getenv("CHARGEIQ_CORS_ORIGINS", "").split(",")
                               if value.strip()),
        )


class TimedBudget(RequestBudget):
    def __init__(self, seconds):
        super().__init__(12, nlr=4, ors=8)
        self.deadline = monotonic() + seconds

    def take(self, provider, operation):
        if monotonic() >= self.deadline:
            raise ProviderError(provider, operation, "deadline_exceeded")
        super().take(provider, operation)


class Runtime:
    def __init__(self, settings, providers=None):
        self.settings = settings
        self._analytics = None
        self._lock = Lock()
        self._workers = ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix="chargeiq")
        self._slots = asyncio.BoundedSemaphore(settings.workers)
        self._waiting = 0
        self.clients = {}
        self.configured = {}
        for name, key_name, factory in (("nlr", "NLR_API_KEY", NlrClient), ("ors", "ORS_API_KEY", OrsClient)):
            if providers is not None:
                self.configured[name] = name in providers
                if settings.providers_enabled and name in providers:
                    self.clients[name] = providers[name]
                continue
            key = api_key(key_name)
            self.configured[name] = bool(key) and all(33 <= ord(char) <= 126 for char in key)
            if settings.providers_enabled and self.configured[name]:
                self.clients[name] = factory(key, timeout=3, attempts=1)

    def close(self):
        self._workers.shutdown(wait=True, cancel_futures=True)
        if self._analytics is not None:
            self._analytics.close()

    async def run(self, operation, *args, **kwargs):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.work_seconds
        if self._slots.locked():
            if self._waiting >= self.settings.waiting_slots:
                raise ApiError(503, "server_busy", "The API waiting queue is full. Retry shortly.")
            self._waiting += 1
            try:
                with fail_after(min(self.settings.wait_seconds, self.settings.work_seconds)):
                    await self._slots.acquire()
            except TimeoutError:
                raise ApiError(503, "server_busy", "The API wait for a worker expired. Retry shortly.") from None
            finally:
                self._waiting -= 1
        else:
            await self._slots.acquire()
        if loop.time() >= deadline:
            self._slots.release()
            raise ApiError(503, "server_busy", "The API wait for a worker expired. Retry shortly.")
        try:
            work = self._workers.submit(operation, *args, **kwargs)
        except RuntimeError:
            self._slots.release()
            raise ApiError(503, "server_unavailable", "The API worker pool is unavailable.") from None
        work.add_done_callback(lambda _: loop.call_soon_threadsafe(self._slots.release))
        # A running job retains its slot until it really finishes.
        waiter = asyncio.wrap_future(work)
        try:
            return await asyncio.wait_for(waiter, timeout=deadline - loop.time())
        except asyncio.TimeoutError:
            raise ApiError(504, "request_timeout", "The operation exceeded its response deadline.") from None

    def analytics(self):
        with self._lock:
            if self._analytics is None:
                self._analytics = AnalyticalService(self.settings.snapshot_root)
            return self._analytics

    def provider(self, name):
        if not self.settings.providers_enabled:
            raise ApiError(503, "providers_disabled", "External providers are disabled.")
        if name not in self.clients:
            raise ApiError(503, "provider_unconfigured", "A required external provider is unconfigured.")
        return self.clients[name]

    def transportation(self, *required, history=True):
        for name in required:
            self.provider(name)
        nlr, ors = self.clients.get("nlr"), self.clients.get("ors")
        if history:
            try:
                return self.analytics().transportation(nlr, ors)
            except ServingError as exc:
                LOG.info("drive_history_unavailable code=%s", exc.code)
        return TransportationService(nlr, ors)

    def budget(self):
        return TimedBudget(self.settings.work_seconds)
