# trimerge

Merges two edited copies of a table back together. `merge(base, ours, theirs)` gets the table as it was
(`base`) and as two people have changed it, and returns a `Result`.

**Tables.** A table is a dict from id (a string) to record, a record is a dict from field name (a string)
to value. A value is `None`, a boolean, a number, a string, or a list of those. A list holds no value
twice. A field that is `None` is something else than a field that is not there, and a record without
fields is something else than no record. Values are the same only if they are of the same type: `1`, `1.0`
and `True` are three different values, in lists too. Lists are the same if they hold the same values in
the same order.

**Records.**

- A record that one side deleted and the other did not change is deleted.
- A record that one side deleted and the other changed is a conflict of the whole record. The result
  has it as the other side changed it.
- All other records are merged field by field. If both sides added a record with the same id, it is
  merged as if `base` had it without any fields.

**Fields.** Adding, changing and deleting a field are all changes of it.

- If one side did not change the field, the other side's state is taken, exactly as it is.
- If both changed it to the same, that is taken.
- If both changed it differently and both have a list now, and `base` has a list or no such field, the
  lists are merged: it is our list, in its order, without what they removed from the list of `base`, and
  then what they added to it and we do not have, in the order it has in their list.
- Anything else is a conflict. The result has our state of the field; if we deleted it, it is not there.

**Result.** `result.records` is the merged table, and `result.conflicts` a list of
`Conflict(id, field, base, ours, theirs)`, sorted by id and then by field. The last three are the states
on each side, `MISSING` where there is none. In a conflict of a whole record `field` is `None`, the states
are records, and there are no other conflicts of this record.

The three tables are never changed, and the result shares nothing with them: whoever changes a record or
a list in it changes no table.
