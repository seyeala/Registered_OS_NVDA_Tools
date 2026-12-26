We merge our two address books with trimerge and get results that README.md does not allow. README.md is
right, please make the code follow it. Some of what we saw:

- They sorted the phone numbers of a contact, we did not touch them, and the merged contact has the old
  order.
- After a merge our own table had changed.
- A contact for which nothing is filled in yet disappears.

Two things are new.

1. `merge(base, ours, theirs, counters=())`. `counters` names fields that count something. Where all three
   sides have the record, and in it a whole number (not a boolean) for such a field, the changes of both
   sides are added up: from 5, changed to 7 by us and to 4 by them, comes 6, and if both changed it from 5
   to 6, comes 7. That is never a conflict. In every other case the field is merged like any other.

2. `resolve(result, choices)`, to be imported from `trimerge` like `merge`. `choices` is a dict from
   `(id, field)` to `"base"`, `"ours"` or `"theirs"`; for a conflict of a whole record `field` is `None`. It
   returns a new `Result`: for every conflict that is chosen for, the field or the record gets the state
   it has on the chosen side, and is not there if that state is `MISSING`; the conflict is gone. The other
   conflicts stay, in the same order. The result that was given does not change and shares no records and
   no lists with the new one, nor does the new one with itself: nothing that is changed in `records` later
   may change a conflict. A choice for something that is no conflict of this result, or of any other word
   than those three, raises `MergeError`.
