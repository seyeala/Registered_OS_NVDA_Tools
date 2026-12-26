"""Styled ranges of a text: a dict of style name -> sorted list of [start, end]."""


def tidy(ranges):
    """The same characters in as few ranges as possible."""
    out = []
    for start, end in sorted(ranges):
        if start >= end:
            continue
        if out and start < out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def add(styles, start, end, name):
    styles[name] = tidy([*styles.get(name, []), [start, end]])


def remove(styles, start, end, name):
    left = []
    for a, b in styles.get(name, []):
        left += [[a, min(b, start)], [max(a, end), b]]
    styles[name] = tidy(left)


def make_room(styles, pos, length):
    """Move the ranges for text put in at pos."""
    for ranges in styles.values():
        for one in ranges:
            if one[0] > pos:
                one[0] += length
            if one[1] >= pos:
                one[1] += length


def close_up(styles, start, end):
    """Move the ranges for text taken out."""
    def moved(pos):
        return pos if pos <= start else max(start, pos - (end - start))

    for ranges in styles.values():
        for one in ranges:
            one[:] = [moved(one[0]), moved(one[1])]
        ranges[:] = [one for one in ranges if one[0] < one[1]]


def listed(styles):
    return sorted((a, b, name) for name, ranges in styles.items() for a, b in ranges)
