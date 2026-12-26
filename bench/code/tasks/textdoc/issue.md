Two things are wanted.

1. People who write with the editor report: undo sometimes brings the text back but leaves the bold in
   the wrong place, or takes back more than one thing at a time, for instance typing that went on
   after something else was done in between; after an undo, a click on "bold" for a word that is
   bold already makes the redo button go dead; when a macro (a group) fails half way, its first half
   stays in the document; a macro that calls another one needs several undos; and bold text comes out
   of the export in pieces, such as `[bold]one[/bold][bold] two[/bold]`, or takes in letters typed in
   front of it. Make the document behave as README.md says.

2. Add a method `Document.replace(old, new)`. It puts the string `new` in the place of every
   occurrence of the string `old` in the text. Occurrences are looked for from left to right in the
   text as it was before the call and do not overlap: in `aaa`, `aa` occurs once. All of the new
   text has the styles that the first character of the occurrence it replaces had, and no others;
   styles of the rest of the text stay. The whole call is one step for undo, or no step if text and
   styles are the same afterwards. It returns the number of occurrences. An empty `old` raises
   `ValueError`; an empty `new` just takes the occurrences out.
