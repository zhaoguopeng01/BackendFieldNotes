"""Compare two ways of counting requests across a pair of sampled workers."""

# Elapsed seconds, worker A, worker B. A restarts just after the second
# sample and B just after the third. The calculation receives no restart log.
SAMPLES = (
    (0, 40, 10),
    (15, 50, 30),
    (30, 8, 90),
    (45, 108, 6),
    (60, 118, 26),
)


def increments(values):
    """Count observed increments, assuming a fall means a reset to zero."""
    values = tuple(values)
    if any(type(value) is not int or value < 0 for value in values):
        raise ValueError("expected nonnegative integer request counts")
    return tuple(
        new - old if new >= old else new
        for old, new in zip(values, values[1:])
    )


def intervals(samples):
    """Return (start, end, merged change, A change, B change) for each gap."""
    rows = tuple(samples)
    if len(rows) < 2 or any(len(row) != 3 for row in rows):
        raise ValueError("expected at least two rows of (seconds, A, B)")
    times, a, b = zip(*rows)
    if any(type(t) is not int for t in times) or any(
        end <= start for start, end in zip(times, times[1:])
    ):
        raise ValueError("expected strictly increasing integer timestamps")
    da, db = increments(a), increments(b)
    merged = increments(x + y for x, y in zip(a, b))
    return tuple(zip(times, times[1:], merged, da, db))


def compare(samples):
    """Return the merged-first and per-worker totals between the endpoints."""
    gaps = intervals(samples)
    return sum(row[2] for row in gaps), sum(row[3] + row[4] for row in gaps)


if __name__ == "__main__":
    print("seconds   merged     A     B    A+B")
    for start, end, merged, a, b in intervals(SAMPLES):
        label = f"{start}-{end}"
        print(f"{label:<8} {merged:7} {a:5} {b:5} {a + b:6}")
    merged, rebuilt = compare(SAMPLES)
    print(f"merged={merged}  rebuilt={rebuilt}  missed={rebuilt - merged}")
