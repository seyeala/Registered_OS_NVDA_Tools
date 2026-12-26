# sift

Picks records out of a list with a small language: `sift(records, 'age >= 30 and city = "Oslo"')`. Records are
dicts from field name to value, as they come out of a JSON file. `sift` returns a new list of the records
for which the query is true, in the order they came, and changes none of them. A query of nothing but
spaces is true for every record. `Query(text)` reads a query once; its `run(records)` does the same as `sift`.

**Conditions** are `field operator literal`, with the operators `=`, `!=`, `<`, `<=`, `>`, `>=` and `~`.
Spaces between the parts may be left out where the parts can be told apart without them.

**Combining.** `not` binds tighter than `and`, and `and` tighter than `or`; parentheses group. `not` stands
before a condition, a group or another `not`, and is about nothing more than that:
`not a = 1 and b = 2` is `(not a = 1) and b = 2`.

**Words.** `and`, `or`, `not`, `true`, `false` and `null` are words of the language, in capitals or not, and
cannot be names of fields. A field name begins with a letter or `_`, goes on with letters, digits and `_`, and is
taken as it is written. `address.city` is the field `city` of the record that is the value of `address`. A
field that a record does not have counts as `null`, and so does any part of something that is no record.

**Literals** are numbers (`12`, `-3`, `2.5`), `true`, `false`, `null`, and strings in `"` or `'`. Everything in a
string is taken as it is written, spaces and capitals too, but `\` makes the next character part of the
string if it is `\`, `"` or `'`; before any other it is an error.

**Comparing.** Numbers, strings, booleans and `null` are different types, and a boolean is no number.

- `=` is true for equal values of the same type, so `1 = 1.0`, but `true = 1` is false. `null` equals `null`.
- `<`, `<=`, `>` and `>=` compare two numbers, or two strings by their characters. For everything else they
  are false: `null <= null` is.
- `~` is true for two strings if the one in the record contains the other, capitals or not.
- If the value in the record is a list, each of these is true if it is true for at least one value in the list.
- `!=` is always the opposite of `=`.

**Errors.** A query that cannot be read raises `QueryError`. Its `position` is the index in the text of the
first character of the part that cannot stand where it is, the length of the text if something is missing at
its end, the index of the opening quote if a string does not end, and that of the `\` if it is wrong.
