"""Pages as one text."""

from itertools import zip_longest

from .wrap import display_width


def render(pages, layout, gutter=2):
    return "\f\n".join(_page(page, layout.width, gutter) for page in pages)


def _page(columns, width, gutter):
    out = []
    for parts in zip_longest(*columns, fillvalue=""):
        line = (" " * gutter).join(part + " " * (width - display_width(part)) for part in parts)
        out.append(line.rstrip(" ") + "\n")
    return "".join(out)
