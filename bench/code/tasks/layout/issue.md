The pages from this package do not look right. Headings are left alone at the foot of a column, single
lines of a paragraph stand at the top of the next one, and sometimes there are lines missing at the foot
where there was room for them. Text with Chinese in it runs out of its column and pushes the column
beside it to the right, and `10 km` is torn apart although there is a no-break space in it. Please make it
all work as README.md says, also where several of its rules come together.

New: `Layout` gets one more optional argument at the end, `balance=False`. With `balance=True` the columns
of the last page are made about equally long, instead of full ones first and then a short one:

- All pages before the last one are as they are without it, and the last page has the same text as
  without it.
- The text of the last page is filled into columns once more, by the same rules, but with a smaller
  height for all of them: the smallest one at which the text needs no more columns than a page has and
  every column ends where it may (none ends "all the same", as README.md puts it).
- If there is no such height, up to the height of the layout, the last page stays as it is.
