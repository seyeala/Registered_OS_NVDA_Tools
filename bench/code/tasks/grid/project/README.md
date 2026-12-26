# grid

A spreadsheet without a screen.

## Cells

A cell is named by the letters of its column and the number of its row, counted from 1: `A1`, `C12`,
`AA3`. Capital and small letters mean the same in names of cells and of functions.

- `Sheet.set(cell, content)` fills a cell with a number or a text. A text that starts with `=` is a
  formula. `None` and `""` empty the cell.
- `Sheet.content(cell)` gives what was put in, `None` for an empty cell.
- `Sheet.value(cell)` gives the number or text of a cell, `None` for an empty one, and for a formula
  what comes out of it for the contents the sheet has now.
- A name that is none raises `ValueError`.

## Formulas

- Numbers (`12`, `1.5`), texts in double quotes (`"a b"`, no double quotes inside), references
  (`B2`), parentheses. Spaces between these parts do not matter.
- `-` in front of a value binds most closely, then `*` and `/`, then `+` and `-`, then `&`, which
  joins texts. Operators of the same rank are worked out from left to right.
- A reference may have `$` in front of its column, its row or both. For the value this makes no
  difference.
- The functions `SUM`, `COUNT` (how many numbers), `MIN` and `MAX` take one or more arguments divided
  by commas. An argument is a formula of its own or a range, `A1:B3`, written without spaces: all
  cells of the rectangle between two opposite corners, in whichever order these are given. Ranges
  can stand nowhere else.

An empty cell counts as 0 for arithmetic and as an empty text for `&`; a formula that is only a
reference to one has the value 0. For `&` a number that is whole is written without a decimal point,
whether it comes from a division or not. In a range, empty cells and texts are passed over; an
argument that is not a range must give a number. `MIN` and `MAX` of no numbers at all are 0.

## Errors

A formula that has no result has an `Error` as its value, with one of these codes:

- `#SYNTAX!`: it cannot be read, or has an unknown function.
- `#CYCLE!`: it is in a circle, that is, it refers to its own cell, directly, in a range or by way of
  the formulas of other cells. A cell in a circle has this error whatever else its formula holds.
- `#VALUE!`: a text where a number is needed.
- `#DIV/0!`: a division by zero.

If operands, arguments or cells of a range have errors themselves, the first of these is the result,
for every operator and function: the first from the left in the formula, and in a range row by row,
each from the left. So errors go on to all cells that build on a cell with an error.
