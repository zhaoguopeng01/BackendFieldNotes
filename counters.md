# How a rolling restart can hide 140 requests

The sum of two request counters climbs from 50 to 144 in a minute. Every sample is higher than the previous one. A dashboard reports 94 requests, and the graph gives you no reason to suspect a restart.

In this experiment, the service actually completed **234 requests**. Two workers restarted one at a time. On both occasions, traffic on the surviving worker covered up the drop on its neighbor. You can reproduce the missing 140 requests with five rows of data and the Python standard library.

## Read the last column first

Imagine two workers behind one endpoint. Each process increments its own [counter](https://prometheus.io/docs/concepts/metric_types/#counter) once per completed request. A fresh process starts at zero. Each request belongs to exactly one worker.

Sample both workers at the same instant every 15 seconds. The first reading establishes a baseline. Those first 50 requests happened before the minute we're measuring.

| Elapsed seconds | Worker A | Worker B | Service sum |
| ---: | ---: | ---: | ---: |
| 0 | 40 | 10 | 50 |
| 15 | 50 | 30 | 80 |
| 30 | 8 | 90 | 98 |
| 45 | 108 | 6 | 114 |
| 60 | 118 | 26 | 144 |

The last column looks like one healthy counter. Now follow A down the table. It falls from 50 to 8. One interval later, B falls from 90 to 6.

For this controlled rollout, A restarts immediately after the 15-second sample and B immediately after the 30-second sample. No requests finish between either sample and its corresponding reset. The replacement inherits the same worker label, so the next reading appears in the same series.

![The merged series shows 94 requests. Reconstructing each worker separately gives 234 requests.](counters.svg)

## Count one interval by hand

Between seconds 15 and 30, B completes 60 requests. A starts over at zero and completes another 8. Together they handle 68.

The service sum moves from 80 to 98, a gain of just 18. The difference of 50 is exactly the value A had accumulated when it restarted. That old value vanished from the sum at the same time as new requests arrived.

The same thing happens to B in the next interval. A gains 100 and B handles 6 after restarting. The sum rises by 16. This time the missing amount is 90. The two lost baselines add up to 140.

## Run the replay

From this directory, run the example and the tests with Python 3.9 or later.

```sh
python3 counters.py
python3 -m unittest -v test_counters
```

The script prints one line per gap between samples.

```text
seconds   merged     A     B    A+B
0-15          30    10    20     30
15-30         18     8    60     68
30-45         16   100     6    106
45-60         30    10    20     30
merged=94  rebuilt=234  missed=140
```

The key line in [counters.py](counters.py) decides how much work to attribute to a pair of readings.

```python
new - old if new >= old else new
```

When the value falls, the new reading counts the requests observed since the reset. Applying that rule to A and B separately gives 128 and 106 requests respectively. Applying it to the sum misses both resets.

The [tests](test_counters.py) include a second replay with known arrivals. They try every combination of restarting either worker, both workers, or neither at two consecutive boundaries. In all 16 cases, each restart produces a visible drop and the per-worker calculation recovers the full count.

You can also make the error point in the other direction. Try this in a Python session in the same directory.

```python
>>> from counters import compare
>>> compare([(0, 100, 60), (15, 4, 70)])
(74, 14)

```

Here A restarts just after the first sample. The combined value falls from 160 to 74, so the merged calculation treats all 74 as new work. It counts B's previous 60 requests a second time. The actual interval contains 4 completions on A and 10 on B.

## Fix the query at the point where labels disappear

Look for the first place your dashboard or recording rules discard the worker identity. If a rule stores only the service sum, a later query on that series has no way to tell which worker restarted. Start from the raw counters while each distinct label set is still available.

For an estimated request count over five minutes, use [increase](https://prometheus.io/docs/prometheus/latest/querying/functions/#increase) on each series.

```promql
sum by (job) (
  increase(http_requests_total{job="checkout"}[5m])
)
```

For a traffic chart in requests per second, use the ordering recommended in the [Prometheus rate documentation](https://prometheus.io/docs/prometheus/latest/querying/functions/#rate).

```promql
sum by (job) (
  rate(http_requests_total{job="checkout"}[5m])
)
```

Both expressions assume the selected series partition the traffic. If two exporters each report the same upstream total, summing them duplicates the traffic. Check what the metric counts and inspect its [target labels](https://prometheus.io/docs/concepts/jobs_instances/#automatically-generated-labels-and-time-series) before grouping.

The Python example uses every adjacent pair, including the sample at second zero. PromQL [range selectors](https://prometheus.io/docs/prometheus/latest/querying/basics/#range-vector-selectors) exclude the left endpoint and include the right. A one-minute selector evaluated at second 60 would omit the reading at zero. Prometheus also extrapolates to the window boundaries, which can produce fractional estimates. The replay isolates the effect of aggregation order. It doesn't implement the Prometheus query engine.

## Know when the samples run out of evidence

Suppose a worker reads 50, then 58. It might have completed 8 requests uninterrupted. It could also have restarted immediately after the first sample and completed 58. With only those two values, the histories look identical.

Even a visible drop leaves a gap. A worker that climbs from 50 to 55 between scrapes, restarts, and reaches 8 has completed 13 requests. The replay sees 50 followed by 8 and credits only 8. A replacement with a new pod label creates a separate series, which may also lack an initial zero reading.

During a rollout, inspect [resets](https://prometheus.io/docs/prometheus/latest/querying/functions/#resets) before dropping labels.

```promql
resets(http_requests_total{job="checkout"}[5m])
```

Compare the affected series with deployment events and process start times. If you need to account for every completion, reconcile against durable request records. They can preserve work that happened entirely between scrapes.
