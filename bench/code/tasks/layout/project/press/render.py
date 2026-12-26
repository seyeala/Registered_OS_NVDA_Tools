"""Pages as one text."""

from itertools import zip_longest


def render(pages, layout, gutter=2):
    return "\f\n".join(_page(page, layout.width, gutter) for page in pages)


def _page(columns, width, gutter):
    out = []
    for parts in zip_longest(*columns, fillvalue=""):
        line = (" " * gutter).join(part.ljust(width) for part in parts)
        out.append(line.rstrip(" ") + "\n")
    return "".join(out)
