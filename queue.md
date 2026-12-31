# Why `asyncio.Queue.qsize()` can hit zero with every worker busy

Suppose three workers pick up three sections of a report. A fourth task checks `queue.qsize()`, sees zero items and starts assembling the report. How many sections can it count on having?

Zero. You can reproduce that exact moment in Python, hold it for as long as you like, then watch the queue stay empty through a failure, a cancellation and a successful render. Even after `await queue.join()` returns, the report will have just a cover.

## Run a batch you can stop mid-flight

Put [queue_demo.py](queue_demo.py) and [test_queue_demo.py](test_queue_demo.py) in the same directory. Run these commands there with Python 3.12 or 3.13. Both files use only the standard library.

```sh
python3 queue_demo.py
python3 -m unittest -v test_queue_demo
```

The demo prints the same five rows on both versions. The tests include one Python 3.13 shutdown case that skips on 3.12.

```csv
stage,queued,in_flight,succeeded,failed,cancelled,joined
enqueued,3,0,0,0,0,no
claimed,0,3,0,0,0,no
index failed,0,2,0,1,0,no
chart cancelled,0,1,0,1,1,no
cover succeeded,0,0,1,1,1,yes
```

![At zero queue depth, three jobs are in flight. One succeeds, one fails and one is cancelled.](queue.svg)

Read down the `queued` column. Its last change happens on the second row. Now read across that row. All three workers have claimed a section, the output dictionary is empty and a task waiting on `join()` is still blocked. The last three rows explain why the report is incomplete. A graph of queue depth alone would show a flat line through all of them.

## Hold each worker just after `get()`

Each section has a unique name and two [`asyncio.Event` objects](https://docs.python.org/3.12/library/asyncio-sync.html#asyncio.Event). A worker sets `claimed` when it takes ownership. It then waits for the controller to set `release`. Both events start clear.

Here’s the worker from the demo.

```python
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
```

The controller loads all three jobs and starts a task that waits on `queue.join()`. It starts one worker per job, then waits for every `claimed` event before recording the second row. Each event stays set until cleared, so the controller can observe a claim even if it starts waiting after the worker signals.

There’s no guess about how long the workers need. For a closer look, put a breakpoint on `record("claimed")` in `run_demo()`. Inspect `sorted(ledger.active)` and you’ll see `['chart', 'cover', 'index']`. Each entry points to the task that actually took that section. The controller can cancel the chart worker without assuming which task ran first.

## Follow the acknowledgements

An [`asyncio.Queue`](https://docs.python.org/3.12/library/asyncio-queue.html#asyncio.Queue) keeps two counts that change at different times. Adding an item increases both the queue depth and the unfinished count. A successful `get()` removes the item and frees a slot. At the breakpoint, `qsize()` reads zero and the unfinished count is still three. Each call to `task_done()` reduces that second count by one. When it reaches zero, `join()` can return.

In the demo, each worker acknowledges the end of one attempt. Release the index first. Its blank heading raises `MissingHeading`, which the worker records as an expected input error. The worker can exit normally even though that section failed. Unexpected exceptions also get recorded, then propagate to the [task group](https://docs.python.org/3.12/library/asyncio-task.html#task-groups), which cancels the other tasks.

Next, the controller calls `cancel()` on the chart worker. Cancellation is a request. The controller waits for the worker to finish unwinding and checks `cancelled()` before taking the next snapshot. The worker catches [`CancelledError`](https://docs.python.org/3.12/library/asyncio-task.html#task-cancellation) separately because it inherits from `BaseException`. It records the outcome and re-raises so the caller can observe the cancellation.

Notice where the `try` starts. A worker cancelled while waiting for `get()` owns nothing. Once `get()` returns, the worker owes exactly one acknowledgement. Putting `get()` inside a `try` with an unconditional `task_done()` in `finally` could let an idle worker acknowledge somebody else’s work. The queue counts calls without checking job identities. If one item is outstanding, the stray call can wake the waiter early. The worker that actually processed the item then gets a `ValueError` when it tries to acknowledge it.

Release the cover last. Its output is now available, the final acknowledgement wakes the waiter, and the controller awaits that waiter before recording `joined=yes`.

## Decide when to assemble the report

For this fixed batch, check the following equation at every snapshot.

```text
3 = queued + in_flight + succeeded + failed + cancelled
```

After joining, compare the expected section names with the actual outputs. Here `{"cover", "index", "chart"} - ledger.outputs.keys()` leaves `{"index", "chart"}`. The error and cancellation records tell you which section needs corrected input and which might be retried.

Try the one-slot test in isolation.

```sh
python3 -m unittest -v test_queue_demo.QueueTests.test_get_frees_capacity_while_first_job_is_still_active
```

It puts a second section into a queue with `maxsize=1` while the first is still in flight. If you need to limit simultaneous renders, bound the worker count as well.

## Monitor the gap

Expose `render_queue_depth` and `render_in_flight` as gauges. Increment a counter such as `render_attempts_total` when an attempt ends, with an `outcome` label of `succeeded`, `failed` or `cancelled`. Keep individual job IDs in logs. A retry adds a fresh attempt, so track the final report status separately.

Record the start of each active attempt with a monotonic clock. If queue depth stays at zero and the oldest active attempt exceeds the render budget, inspect the worker holding it. A duration histogram updated only when work finishes has no sample yet for that stalled render.

For a finite batch, stop producers before joining. A later `put()` can add more work after the waiter returns. On Python 3.13, [`shutdown(immediate=True)`](https://docs.python.org/3.13/library/asyncio-queue.html#asyncio.Queue.shutdown) can also discard queued items and reduce the unfinished count. Account for those discards separately.

The demo’s ledger lives in memory. If a report must survive a process restart, persist the expected section names and their outcomes so a replacement worker can identify missing sections. Before publishing, check that every required section actually exists.
