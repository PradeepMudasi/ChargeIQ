"""Regression tests for bounded worker admission."""

import asyncio
from threading import Event
import unittest

from backend.runtime import ApiError, Runtime, Settings


class WorkerAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def occupy_worker(self, **settings):
        runtime = Runtime(Settings(workers=1, waiting_slots=1, **settings), providers={})
        started, release = Event(), Event()

        def block():
            started.set()
            release.wait(5)

        self.addAsyncCleanup(asyncio.to_thread, runtime.close)
        self.addCleanup(release.set)
        active = asyncio.create_task(runtime.run(block))
        self.assertTrue(await asyncio.to_thread(started.wait, 2))
        return runtime, release, active

    async def wait_for_waiter(self, runtime):
        async def waiting():
            while runtime._waiting != 1:
                await asyncio.sleep(0)

        await asyncio.wait_for(waiting(), timeout=1)

    async def test_one_waiter_runs_after_release_and_excess_is_rejected(self):
        runtime, release, active = await self.occupy_worker()
        ran = Event()
        waiting = asyncio.create_task(runtime.run(ran.set))
        await self.wait_for_waiter(runtime)
        self.assertFalse(ran.is_set())
        with self.assertRaises(ApiError) as rejected:
            await runtime.run(self.fail, "Rejected work executed")
        self.assertEqual((rejected.exception.status, rejected.exception.code), (503, "server_busy"))
        self.assertIn("queue is full", rejected.exception.message)
        release.set()
        await asyncio.gather(active, waiting)
        self.assertTrue(ran.is_set())

    async def test_wait_expiry_never_submits_work_and_releases_admission(self):
        runtime, release, active = await self.occupy_worker(wait_seconds=.02)
        ran = Event()
        with self.assertRaises(ApiError) as expired:
            await runtime.run(ran.set)
        self.assertEqual((expired.exception.status, expired.exception.code), (503, "server_busy"))
        self.assertIn("expired", expired.exception.message)
        release.set()
        await active
        await runtime.run(lambda: None)
        self.assertFalse(ran.is_set())

    async def test_cancelled_waiter_leaves_room_for_another_request(self):
        runtime, release, active = await self.occupy_worker()
        cancelled = asyncio.create_task(runtime.run(self.fail, "Cancelled work executed"))
        await self.wait_for_waiter(runtime)
        cancelled.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await cancelled
        waiting = asyncio.create_task(runtime.run(lambda: "finished"))
        await self.wait_for_waiter(runtime)
        release.set()
        await active
        self.assertEqual(await waiting, "finished")
