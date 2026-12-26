"""Which band holds when."""

from .model import Band

DAY = 24 * 60
WEEK = 7 * DAY
BASE = Band("base", 0, DAY, 0)

_known = {}


def band_at(tariff, minute):
    """The band that holds in a minute of the month."""
    key = (tariff.name, minute % WEEK)
    if key not in _known:
        _known[key] = _find(tariff.bands, minute)
    return _known[key]


def _find(bands, minute):
    weekday, time = minute // DAY % 7, minute % DAY
    for band in bands:
        if weekday not in band.days:
            continue
        if band.start < band.end:
            if band.start <= time < band.end:
                return band
        elif time >= band.start or time < band.end:
            return band
    return BASE


def pieces(tariff, start, end):
    """(band, start, end) for the parts of a span in which the band stays the same."""
    out = []
    while start < end:
        midnight = start - start % DAY
        marks = [midnight + DAY, end]
        for band in tariff.bands:
            marks += [midnight + band.start, midnight + band.end]
        stop = min(mark for mark in marks if mark > start)
        out.append((band_at(tariff, start), start, stop))
        start = stop
    return out
