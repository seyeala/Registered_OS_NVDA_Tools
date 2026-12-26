# plait

Small text templates. `Template(source).render(data)` fills a template with a dict of data and returns
the text. A template can be rendered many times.

## Tags

- `{path}` or `{path | filter | filter ...}` puts in a value.
- `{#each name in path} ... {#none} ... {/each}` repeats its first part for each item of a list, which is called
  `name` there. If there is no item, the part after `{#none}` is used once; `{#none}` may be left out.
- `{#if path} ... {#else} ... {/if}` uses the first part if the value counts as true, else the second, which may
  be left out. `{#if not path}` is the other way round.
- `{{` stands for one `{`. A `}` outside of a tag is an ordinary character.

A tag ends at the first `}` that is not inside double quotes. A `Template` whose source has a tag that is not
known, not closed, not whole or out of place, or a filter that is not known, raises `TemplateError` when it is made.

A tag that begins with `{#` or `{/` and stands alone on its line, with nothing but spaces and tabs around it,
takes the whole line away: the spaces, the tabs and the end of the line, if it has one (the last line may
have none).

## Values

- A path is one or more names joined by dots. The first is looked up in the data, each other one in the value
  before it: as a key of a dict, or, if it is a number, as a position in a list, counted from 0. Whatever
  cannot be found is missing. `None` is the same as missing.
- As text, a missing value is empty, `True` is `yes`, `False` is `no`, a list is its items as text joined by
  `, `, and all else is what `str` gives.
- In a condition these are false: a missing value, `False`, empty text, an empty list and an empty dict.
  All else is true, and so is the number 0.
- `{#each}` over anything but a list is like one over an empty list.
- Inside `{#each}`, `name` hides a value of the same name, and `loop.number` (from 1) and `loop.last` (true for the
  last item) tell about the innermost loop around the tag. The part after `{#none}` is not inside in this
  sense. After `{/each}` all names mean again what they meant before it. The data given to `render` never change.

## Filters

They are applied from left to right. An argument is a whole number or text in double quotes, which may contain
any character but a double quote.

- `upper`, `lower`, `trim` (no white space at the ends) and `cut N` (only the first N characters) work on the
  value as text.
- `join "text"` makes text of a list, with the given text between the items. All else it leaves as it is.
- `default "text"` gives the text in place of a missing value.
- `raw`: see below.

A missing value stays missing in every filter but `default`, which can thus stand anywhere.

Values are put into HTML: after all filters, `&`, `<`, `>` and `"` in the text of a value become `&amp;`, `&lt;`,
`&gt;` and `&quot;`, wherever the text came from. If `raw` is among the filters, at any place, this is not done. The
text of the template itself is never changed.
