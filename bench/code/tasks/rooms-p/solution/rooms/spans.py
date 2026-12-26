"""Arithmetic on half-open spans."""


def overlap(a, b):
    """Whether two spans share a minute."""
    return a[0] < b[1] and b[0] < a[1]


def merge(spans):
    """The same minutes as as few spans as possible, by start."""
    out = []
    for start, end in sorted(spans):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def gaps(spans, start, end):
    """The parts of (start, end) that no span covers."""
    out = []
    at = start
    for left, right in merge(spans):
        if right <= start or left >= end:
            continue
        if left > at:
            out.append((at, left))
        at = max(at, right)
    if at < end:
        out.append((at, end))
    return out
