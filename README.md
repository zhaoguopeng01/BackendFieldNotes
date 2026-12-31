# Two ways a dashboard can hide work

A service counter rises at every reading. A render queue sits at zero. Should you trust the request total or publish the report?

These two Python tutorials let you replay each decision with a fixed set of inputs. Both run offline with the standard library.

## [How a rolling restart can hide 140 requests](counters.md)

Five samples from two workers give you two estimates for the same minute. Adding counters first gives 94 requests. Tracking the workers separately recovers all 234 in this example. Try a different restart pattern and the same mistake can inflate the total.

## [Why an asyncio queue can hit zero with every worker busy](queue.md)

Pause three workers just after they claim their jobs. Follow a failed render, a cancellation and a success. Then decide whether the report is ready by inspecting what the workers produced.

## Reproduce both examples

Run the following commands from the repository directory with Python 3.12 or 3.13.

```sh
python3 counters.py
python3 queue_demo.py
python3 -m unittest -v
```

The test suite covers visible and hidden restarts, queue capacity, cancellation before and after a claim, and incorrect acknowledgements. One extra test exercises immediate queue shutdown on Python 3.13 and skips on 3.12.
