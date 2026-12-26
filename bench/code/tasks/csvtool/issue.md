We load a table, change something, save it, load it again, and it is not the same any more: remarks
that were empty are missing afterwards, a list with one column got shorter, very small prices come
back as something like `1E-7`. Loading also turns our article numbers (`0042`) and a few other things
that are no numbers into numbers. The line in an error message was wrong for a file with long remarks. A
list sorted backwards begins with the rows that have no value, and some of our averages are not what we
get by hand. Please make all of it do what README.md says; these are only the cases we have noticed.

New: `Table.pivot(row, column, value, how)`. The first three are names of columns, `how` is as in
`group`. It returns a table like this:

- One row for every different value in the column `row`, in the order in which they first appear. The
  first column holds that value and is named like the column `row`.
- Then one column for every different value in the column `column`, from the smallest to the greatest
  value, a missing one last. It is named with the value as `dump` writes it, but never in quotes; for
  the missing value the name is `(missing)`. If this gives two columns the same name, `TableError` is
  raised as for any table.
- In a cell stands `how` of the column `value` over all rows that have both, worked out as in `group`. If
  there are no such rows at all, that is 0 for `count` and a missing value for the others.
- Missing values in `row` or `column` count as the same, as in `group`.
