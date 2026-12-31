"""Exercise both sides of the get() boundary without scheduling sleeps."""

import asyncio
import unittest
from unittest.mock import patch

from queue_demo import Job, Ledger, Snapshot, process_one, run_demo


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_trace(self):
        rows = await asyncio.wait_for(run_demo(), timeout=5)
        self.assertEqual(rows, [
            Snapshot("enqueued", 3, 0, 0, 0, 0, False),
            Snapshot("claimed", 0, 3, 0, 0, 0, False),
            Snapshot("index failed", 0, 2, 0, 1, 0, False),
            Snapshot("chart cancelled", 0, 1, 0, 1, 1, False),
            Snapshot("cover succeeded", 0, 0, 1, 1, 1, True),
        ])
        for row in rows:
            outcomes = row.succeeded + row.failed + row.cancelled
            self.assertEqual(row.queued + row.in_flight + outcomes, 3)

    async def test_get_frees_capacity_while_first_job_is_still_active(self):
        queue = asyncio.Queue(maxsize=1)
        ledger = Ledger()
        cover = Job("cover", "Report")
        index = Job("index", "")
        queue.put_nowait(cover)
        with self.assertRaises(asyncio.QueueFull):
            queue.put_nowait(index)

        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            worker = group.create_task(process_one(queue, ledger))
            await cover.claimed.wait()
            queue.put_nowait(index)
            self.assertEqual(queue.qsize(), 1)
            self.assertEqual(ledger.active, {"cover": worker})
            self.assertFalse(ledger.outputs)
            cover.release.set()
            await worker
            index.release.set()
            await process_one(queue, ledger)
            await queue.join()

        self.assertEqual(ledger.outputs, {"cover": "# Report\n"})
        self.assertEqual(ledger.errors, {"index": "index has no heading"})
        self.assertFalse(ledger.active)

    async def test_cancel_before_claim_leaves_queue_alone(self):
        queue = asyncio.Queue()
        ledger = Ledger()
        entered = asyncio.Event()

        async def wait_for_work():
            entered.set()
            await process_one(queue, ledger)

        async with asyncio.timeout(5):
            worker = asyncio.create_task(wait_for_work())
            await entered.wait()
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
            await queue.join()
        self.assertEqual(ledger, Ledger())

    async def test_cancel_after_claim_records_one_terminal_attempt(self):
        queue = asyncio.Queue()
        ledger = Ledger()
        chart = Job("chart", "Daily totals")
        queue.put_nowait(chart)

        async with asyncio.timeout(5):
            worker = asyncio.create_task(process_one(queue, ledger))
            await chart.claimed.wait()
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
            await queue.join()

        self.assertEqual(ledger, Ledger(cancelled={"chart"}))
        with self.assertRaises(ValueError):
            queue.task_done()

    async def test_stray_acknowledgement_can_release_join_early(self):
        queue = asyncio.Queue()
        queue.put_nowait(Job("cover", "Report"))
        job = await queue.get()
        # Simulate a second worker acknowledging without receiving a job.
        queue.task_done()
        await asyncio.wait_for(queue.join(), timeout=5)
        self.assertFalse(job.release.is_set())
        with self.assertRaises(ValueError):
            queue.task_done()

    async def test_unexpected_error_reaches_caller_after_cleanup(self):
        queue = asyncio.Queue()
        ledger = Ledger()
        cover = Job("cover", "Report")
        cover.release.set()
        queue.put_nowait(cover)
        with patch("queue_demo.render", side_effect=RuntimeError("renderer broke")):
            with self.assertRaisesRegex(RuntimeError, "renderer broke"):
                await process_one(queue, ledger)
        await asyncio.wait_for(queue.join(), timeout=5)
        self.assertEqual(ledger, Ledger(errors={"cover": "renderer broke"}))

    @unittest.skipUnless(hasattr(asyncio.Queue, "shutdown"), "requires Python 3.13+")
    async def test_immediate_shutdown_can_discard_unclaimed_work(self):
        queue = asyncio.Queue()
        job = Job("cover", "Report")
        queue.put_nowait(job)
        queue.shutdown(immediate=True)
        await asyncio.wait_for(queue.join(), timeout=5)
        self.assertEqual(queue.qsize(), 0)
        self.assertFalse(job.claimed.is_set())
        with self.assertRaises(asyncio.QueueShutDown):
            queue.get_nowait()


if __name__ == "__main__":
    unittest.main()
