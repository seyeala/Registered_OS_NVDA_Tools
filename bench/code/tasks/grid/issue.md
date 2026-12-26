Two things are wanted.

1. Values cannot be trusted. After a change some cells still show what they had before, `=10-3-2` gives
   9, a sum over cells of which one has an error looks fine, `="page " & 4/2` gives `page 2.0`, a
   range written from its lower right corner is taken for empty, and a cell in a circle does not
   always say so. Make the sheet behave as README.md says.

2. Add `Sheet.insert_rows(row, count=1)` and `Sheet.delete_rows(row, count=1)`.

   - `insert_rows` puts `count` empty rows in front of the row with the number `row`: the contents of
     that row and of all below it move down. `delete_rows` takes out `count` rows from `row` on, with
     their contents, and everything below them moves up. `row` or `count` below 1 raises `ValueError`.
   - Formulas in all cells, moved or not, go on referring to the same cells as before: where a cell
     has moved, the row in each reference to it is changed. `$` makes no difference to this. This also
     holds for references to empty cells.
   - Both corners of a range follow their cells in the same way when rows are inserted. So a range
     grows when rows are inserted between its first and its last row, and moves when they are inserted
     in front of its first.
   - A reference to a cell in a deleted row is replaced by `#REF!`. A range loses the deleted rows and
     goes on holding all the cells that are left of it; if none are left, `#REF!` takes the place of
     the whole range. A range whose rows change keeps the order in which its corners were written.
   - `#REF!` in a formula can be read from now on, wherever a value can stand, and gives
     `Error("#REF!")`, which spreads like other errors.
   - `content` gives the changed formulas. Nothing in them is changed but the row numbers of
     references and what is replaced by `#REF!`: spaces, small letters, `$` and numbers stay as they
     were typed. Texts in quotes, contents that are no formulas, and formulas that cannot be read are
     never changed.
