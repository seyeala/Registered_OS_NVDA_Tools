Two things are wanted.

1. Our pages come out wrong in several places. A name such as `R&D` that is cut to a few characters or put in
   upper case shows broken entities, while a list of names that contains `<` is not made safe at all. A
   price of 0 is treated as if there were no price. After a loop, a value that has the same name as the loop's
   is gone from the page, and the second page made from the same data differs from the first. Separators
   like `" | "` or `"}"` in a filter do not work. There may be more: make templates work as README.md says.

2. Add a tag `{#between}` for what is put between the items of a loop:
   `{#each x in xs}{x}{#between}, {/each}` gives `a, b, c`.
   - The part after `{#between}` is used after each item but the last. It is inside the loop: the loop's name,
     `loop.number` and `loop.last` are those of the item just before it. It may contain any tags.
   - An `{#each}` may have one `{#between}` and one `{#none}`, both or neither, in either order; each part
     goes up to the next of these tags or to `{/each}`. A second one of a kind raises `TemplateError`, as does
     a `{#between}` that is not directly in an `{#each}`, for instance in an `{#if}` inside of it.
   - The rule in README.md about a tag alone on its line holds for it too.
