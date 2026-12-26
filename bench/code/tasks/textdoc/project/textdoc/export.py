"""Writing a document with tags."""


def markup(document):
    spans = document.spans()
    out = []
    opened = []
    for pos in range(len(document.text) + 1):
        ending = {name for _, end, name in spans if end == pos}
        starting = [name for start, _, name in spans if start == pos]
        again = []
        while ending:
            name = opened.pop()
            out.append(f"[/{name}]")
            if name in ending:
                ending.remove(name)
            else:
                again.append(name)
        for name in sorted(starting + again):
            out.append(f"[{name}]")
            opened.append(name)
        out.append(document.text[pos:pos + 1])
    return "".join(out)
