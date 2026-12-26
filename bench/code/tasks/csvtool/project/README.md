# tables

Small tables out of delimited text, and back.

A `Table(names, rows)` has names for its columns, which must all be different (`TableError`), and rows,
which are kept as tuples. `None` stands for a missing value; it is not the same as the empty text `""`.
Whatever takes the name of a column raises `TableError` if there is none. No method changes the table.

## Text

`parse(text, delimiter=",")` reads a table of texts. The first record gives the names.

- A line ends with `\n` or `\r\n`; the last one need not. A `\r` anywhere else is an ordinary character,
  and so are spaces.
- A field that begins with `"` goes on to the next single `"`; two of them, `""`, stand for one `"`. In
  between, delimiters and line ends are part of the value, just as they are. After the closing `"` must
  come a delimiter, a line end or the end of the text. In a field that does not begin with `"`, a `"` is
  an ordinary character.
- A field with nothing at all in it is a missing value. `""` is the empty text.
- Blank lines before the names are skipped, and so are blank lines after them, unless the table has only
  one column: there a blank line is a row with a missing value.
- `TableError` is raised if there are no names, a name is missing, a quoted field is not closed or goes
  on after its closing `"`, or a row has not as many fields as there are names. Its `line` is the number
  of the line on which the record with the fault begins. Lines are counted from 1 as they are in the
  text, blank ones and those that end inside quotes too.

`dump(table, delimiter=",")` writes a table so that `parse` gives back the same names, and the same rows
with every value as text. Every record ends with `\n`. A field is put in quotes only where it is needed:
if it is the empty text or contains the delimiter, `"`, `\n` or `\r`. Numbers are written with plain
digits, never with an exponent, and with all their decimal places; dates as `2024-02-29`.

## Kinds of columns

`typed(table)` turns a table of texts into one with values. Each column is of the first of these kinds
that all its texts are of; missing values stay missing and do not count. A column with nothing but
missing values stays as it is. Whether a text was in quotes makes no difference.

1. whole number, an `int`: digits 0 to 9, perhaps after a `-`, with nothing else, not even spaces. A
   number of more than one digit does not begin with 0, so `007` is not a number.
2. number, a `Decimal`: the same, and perhaps a `.` with at least one digit after it.
3. date, a `datetime.date`: `YYYY-MM-DD`, if there is such a day.
4. text.

## Questions

- `table.column(name)` is the list of its values.
- `table.sorted_by(name, reverse=False)` sorts the rows by one column. Rows with the same value stay in
  their order, and rows with a missing value come last. Both hold with `reverse` as well.
- `table.group(by, totals)` has one row for all rows that have the same values in the columns `by` (a
  list), in the order in which these first appear. Missing values count as the same. Its columns are
  those of `by` and one for each `(how, name)` of `totals`, named like `sum(price)`. With no `by` there is
  exactly one row, even if the table is empty.
- `how` is `count`, `sum`, `min`, `max` or `mean`, anything else raises `TableError`. Each looks only at
  values that are not missing. `count` says how many these are; the others are missing if there are
  none. `sum` and `mean` need numbers (`TableError`). `mean` is a `Decimal` rounded to 4 places, a half
  away from zero.
