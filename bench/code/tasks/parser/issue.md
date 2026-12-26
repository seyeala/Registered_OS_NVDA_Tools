We let our users write sift queries, and they complain about answers that do not agree with README.md. What
README.md says is what we want, so please make the code do that, everywhere. For example:

- `not city = "Oslo" and age > 30` finds somebody of 20 in Oslo.
- `tags != "vip"` finds people who have the tag `vip`.
- `active = 1` finds records in which `active` is `true`.
- In a search for `"New  York"`, with two spaces, somebody got the results of a search with one space that
  was made before.

We also want the language to grow by three things.

1. `field in (literal, literal, ...)` is true if `field = literal` is true for at least one of the literals.
   There must be at least one. `field not in (...)` is the opposite.

2. `field between low and high` is true if the value is at least `low` and at most `high`, as `>=` and `<=`
   compare. For a list it is true if this holds for at least one value in it: the same one for both. `field
   not between low and high` is the opposite. The `and` in it belongs to `between`; whatever comes after
   `high` goes on as before.

3. At the end of a query, or as the whole query, `order by field, field desc, ...` sorts the result. After
   each field may stand `asc`, which is the default, or `desc`.
   - Values are sorted by type first: numbers, then strings, then booleans. Numbers are sorted by size,
     strings by their characters as `<` does, and `false` comes before `true`. `desc` turns all of this
     round, types included.
   - `null`, fields that are not there, lists and records come after everything else, with `desc` too, and
     are ties among themselves.
   - Ties are decided by the next field. If all fields tie, the records stay in the order they came,
     with `desc` too.

`in`, `between`, `order`, `by`, `asc` and `desc` may be written in capitals or not, like the other words. But
some of our users have fields of these names, so unlike the other words they must still work as field names
wherever a field is expected: `order = 3 and in in (1, 2) order by order desc, by` is a good query. Only where
a query begins, `order` followed by the word `by` always starts the sorting. The new parts raise `QueryError`
as README.md describes it.
