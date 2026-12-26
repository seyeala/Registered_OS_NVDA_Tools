"""Cuts a source into text and tags."""

from .errors import TemplateError


def scan(source):
    """A list of ("text", text) and ("tag", what stands between the braces)."""
    out = []
    text = ""
    at = 0
    while at < len(source):
        if source.startswith("{{", at):
            text += "{"
            at += 2
        elif source[at] == "{":
            end = _end(source, at)
            tag = source[at + 1 : end].strip()
            if tag[:1] in ("#", "/"):
                blank, following = _alone(source, at, end + 1)
                if following is not None:
                    text = text[: len(text) - blank]
                    end = following - 1
            out += [("text", text), ("tag", tag)]
            text = ""
            at = end + 1
        else:
            text += source[at]
            at += 1
    out.append(("text", text))
    return [(kind, value) for kind, value in out if kind == "tag" or value]


def _end(source, at):
    """Where the tag that begins at `at` ends."""
    quoted = False
    for end in range(at, len(source)):
        if source[end] == '"':
            quoted = not quoted
        elif source[end] == "}" and not quoted:
            return end
    raise TemplateError("a tag is not closed")


def _alone(source, start, end):
    """The blanks before a tag that is alone on its line, and where the next line begins."""
    line = source.rfind("\n", 0, start) + 1
    following = source.find("\n", end)
    if following < 0:
        following = len(source)
    if source[line:start].strip(" \t") or source[end:following].strip(" \t"):
        return 0, None
    return start - line, min(following + 1, len(source))
