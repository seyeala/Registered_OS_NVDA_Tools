"""Which band holds when."""

from .model import Band

DAY = 24 * 60
BASE = Band("base", 0, DAY, 0)


def band_at(tariff, minute):
    """The band that holds in a minute of the month."""
    weekday, time = minute // DAY % 7, minute % DAY
    for band in tariff.bands:
        if band.start < band.end:
            if weekday in band.days and band.start <= time < band.end:
                return band
        elif time >= band.start and weekday in band.days:
            return band
        elif time < band.end and (weekday - 1) % 7 in band.days:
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
