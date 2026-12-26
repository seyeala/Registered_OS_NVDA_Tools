# textdoc

A text document with styles, for an editor. Positions count characters from 0; a range `start, end`
holds `start` but not `end`.

## Editing

- `Document(text="")` starts with a text without styles. `Document.text` is the text now.
- `insert(pos, text)` puts text in at `pos`. It gets all the styles of the character before `pos`,
  and no others: typing at the end of a bold word goes on in bold, typing in front of it does not.
  Text put in at 0 has no style.
- `delete(start, end)` takes characters out.
- `style(start, end, name)` gives a style, such as `"bold"`, to all characters of a range, and
  `unstyle(start, end, name)` takes it from them. A character may have several styles; each is either
  there or not there.
- `spans()` lists the styles as `(start, end, name)`, sorted. Each span is as long as possible: spans
  of the same style never touch or overlap, and none is empty.
- A position outside the text or an `end` before `start` raises `ValueError`, and nothing is changed.

## Undo

- `undo()` takes back the last step, `redo()` brings back the step last undone. Both restore text and
  styles exactly, and return whether there was anything to do.
- Each edit is a step, but an edit that leaves text and styles as they are (`insert` of nothing,
  bold on what is bold already) is none.
- A new step makes everything that was undone impossible to redo. An edit that is no step does not.
- Typing is taken back in one go: an `insert` of one character directly behind the character put in by
  the `insert` before it belongs to the same step, if that one was of one character too. A run ends
  with a line break, which still belongs to it. It also ends with anything that comes in between:
  another step, an undo or a redo, or the start or end of a group. An edit that is no step does not
  end it.
- `with document.group():` makes one step of all edits inside it, or none if text and styles are the
  same at its end as they were at its start. A group inside another belongs to the outer one. Inside a
  group `undo()` and `redo()` raise `RuntimeError`.
- If an exception leaves a group, everything is as it was when that group began: text, styles, and
  what can be undone and redone. The exception goes on. If it was a group inside another and the outer
  one catches the exception, the outer group goes on from there.

## Export

`textdoc.markup(document)` writes the document with tags: `[bold]` where a style starts and `[/bold]`
where it ends. Tags are properly nested: the one opened last is closed first. Where a style ends while
others opened after it go on, those are closed before it and opened again after it. At one position
all closing comes before all opening. Styles that open at the same position open in the order of
their names, whether they start there or are opened again. No tag is closed and opened again without
such a need.
