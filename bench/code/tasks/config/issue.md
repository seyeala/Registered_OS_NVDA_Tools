Three things are wanted.

1. Settings come out wrong, and not always in the same way. The settings of a profile change when we
   only read another one that builds on it, or keep their old value after a profile has been defined
   anew; with two parents that have a parent in common, values of the first parent are lost; some
   results have keys like `hosts+` or a `None` in them; and there is trouble with references: `True`
   in an address, a `${...}` that was meant to stay as it is but was replaced after all, and `db.host`
   not found when `db` is itself a reference. Make the settings behave as README.md says.

2. A key with a `-` at its end takes items out of a list: `"hosts-": ["a"]` removes from the list
   `hosts` every item equal to one of those given. Items are compared as they are written, before
   references are looked up. If there is no `hosts` so far, nothing happens, and no `hosts` comes into
   being; if one of the two is not a list, that is a fault as with `+`. If a dict has several of
   `hosts`, `hosts-` and `hosts+`, they are applied in this order, wherever they stand in it.
   Otherwise all that README.md says of `+` holds for `-` too.

3. Add a method `Config.diff(before, after)` that takes the names of two profiles and compares their
   settings, with references looked up. It returns a list of `(path, old, new)`. Where both sides have
   a dict, its keys are compared, at every depth; any other two values that are not equal give one
   entry with the two whole values. If one side has no such setting, its value in the entry is
   `layers.MISSING`, a new constant. The list is sorted by the path as a text, by plain comparison of
   strings. Equal settings give an empty list.
