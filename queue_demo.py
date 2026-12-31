"""Trace a fixed batch of three Markdown rendering attempts."""

import asyncio
import csv
import sys
from dataclasses import dataclass, field, fields


@dataclass
class Job:
    part: str
    heading: str
    claimed: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class Ledger:
    active: dict[str, asyncio.Task] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    cancelled: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Snapshot:
    stage: str
    queued: int
    in_flight: int
    succeeded: int
    failed: int
    cancelled: int
    joined: bool


class MissingHeading(ValueError):
    """One section cannot be rendered because its title is blank."""


def render(job: Job) -> str:
    if not job.heading.strip():
        raise MissingHeading(f"{job.part} has no heading")
    return f"# {job.heading}\n"


async def process_one(queue: asyncio.Queue[Job], ledger: Ledger) -> None:
    owner = asyncio.current_task()
    assert owner is not None
    job = await queue.get()
    try:
        ledger.active[job.part] = owner
        job.claimed.set()
        await job.release.wait()
        ledger.outputs[job.part] = render(job)
    except asyncio.CancelledError:
        ledger.cancelled.add(job.part)
        raise
    except Exception as exc:
        ledger.errors[job.part] = str(exc)
        if not isinstance(exc, MissingHeading):
            raise
    finally:
        del ledger.active[job.part]
        queue.task_done()


async def run_demo() -> list[Snapshot]:
    cover = Job("cover", "Quarterly report")
    index = Job("index", "")
    chart = Job("chart", "Daily totals")
    jobs = (cover, index, chart)
    queue: asyncio.Queue[Job] = asyncio.Queue(maxsize=len(jobs))
    for job in jobs:
        queue.put_nowait(job)

    ledger = Ledger()
    rows = []
    joining = asyncio.Event()

    async def watch_join() -> None:
        joining.set()
        await queue.join()

    def record(stage: str) -> None:
        rows.append(Snapshot(
            stage, queue.qsize(), len(ledger.active), len(ledger.outputs),
            len(ledger.errors), len(ledger.cancelled), waiter.done(),
        ))

    async with asyncio.TaskGroup() as group:
        waiter = group.create_task(watch_join())
        await joining.wait()
        record("enqueued")

        for _ in jobs:
            group.create_task(process_one(queue, ledger))
        for job in jobs:
            await job.claimed.wait()
        record("claimed")

        index_worker = ledger.active["index"]
        index.release.set()
        await index_worker
        record("index failed")

        chart_worker = ledger.active["chart"]
        chart_worker.cancel()
        # Wait for cleanup without propagating the child's expected cancellation.
        await asyncio.wait({chart_worker})
        if not chart_worker.cancelled():
            raise RuntimeError("chart worker ignored cancellation")
        record("chart cancelled")

        cover.release.set()
        await waiter
        record("cover succeeded")

    return rows


def main() -> None:
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(column.name for column in fields(Snapshot))
    for row in asyncio.run(run_demo()):
        writer.writerow((
            row.stage, row.queued, row.in_flight, row.succeeded, row.failed,
            row.cancelled, "yes" if row.joined else "no",
        ))


if __name__ == "__main__":
    main()
