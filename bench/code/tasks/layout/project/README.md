# press

Sets text in lines, columns and pages for printers with characters of one width.

## Lines

`display_width(text)` is the number of places a text takes. A character that Unicode calls wide or
fullwidth (`east_asian_width` `W` or `F`) takes two, a combining character (`combining` is not 0) none,
and every other one takes one. Every width in this package is meant like that.

`wrap(text, width, indent=0)` returns the lines of a text.

- Words are separated by any number of spaces, tabs and line ends (`\n`, `\r`), and by nothing else.
  There is one space between two words of a line, and no space at its end. A no-break space (`U+00A0`)
  belongs to the word it is in; in the line it is written as an ordinary space.
- The first line begins with `indent` spaces, which count to its width.
- Every line takes as much as fits, word by word. Words may be parted after a hyphen `-` that has a letter
  or digit on either side of it (`isalnum`); the hyphen stays in the line that ends there.
- Only what does not fit in a line that has nothing but its indent in it so far is cut anywhere: the
  line takes as many characters as fit, and the rest goes on in the next line in the same way. What
  comes after it follows in the line in which it ends, as usual.
- A text without words has no lines. A `width` below 2, or an `indent` below 0 or above `width - 2`,
  raises `LayoutError`.

## Columns and pages

A `Block` is a paragraph or a heading. `Layout(width, height, columns=1, gap=1)` says how wide a column
is, how many lines it holds, how many columns a page has, and how many blank lines are between two
blocks. `LayoutError` is raised for a `height` or a number of `columns` below 1 or a `gap` below 0.

`layout.pages(blocks)` returns a list of pages; a page is a list of columns and a column a list of lines.
Every page has all its columns but the last one, which may have fewer; no column is empty, and without
text there are no pages. A block without words is treated as if it were not there.

- The `gap` blank lines between two blocks count to the height of the column. They are left out where a
  new column begins between the blocks: no column begins or ends with them.
- A column may end between any two lines except
  - in a block that has `keep`,
  - in a block with fewer than two of its lines before that place, or fewer than two after it (all lines
    of the block count, in whichever column they are),
  - between a block that has `with_next` and the block after it.
- The columns are filled one after another. Each takes as many lines as it can hold and still end in a
  place where it may, or with the end of the text. Only if there is no such place within its height,
  it takes as many lines as it can hold and ends there all the same.

`render(pages, layout, gutter=2)` makes one text of it. The columns of a page stand side by side, each as
wide as `layout.width` says, with `gutter` spaces between them. No line has spaces at its end, and each
ends with `\n`. Between two pages stands a line with only `\f` in it.
