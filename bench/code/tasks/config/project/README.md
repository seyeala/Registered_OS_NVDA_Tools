# layers

Settings of a program, in profiles that build on each other.

## Profiles

- `Config.define(name, values, extends=())` defines a profile, or replaces the one of that name.
  `values` is a dict with texts as keys; its values are numbers, booleans, texts, `None`, lists and
  dicts of the same sort. `extends` names the profiles it builds on; they may be defined later.
- `Config.all(name)` gives all settings of a profile as one dict, and `Config.get(name, path)` the
  setting at a path like `"db.host"`. Both always go by the profiles as they are defined now.
- Dicts given to `define` are not changed, and changing them or a result afterwards has no effect on
  the settings.
- Whatever cannot be answered raises `ConfigError` when it is asked for: a profile that does not
  exist, extends itself (also by way of others) or extends one that does not exist; a path without a
  setting; and the faults named below.

## Putting profiles together

The values of the profiles are applied one after the other, later ones over earlier ones. First come
the profiles in `extends`, in the order given there, each after those that it extends itself; the
profile asked for comes last. A profile that is reached in several ways is applied only once, at the
first place where it comes up.

Applying values to the settings so far goes key by key:

- A dict over a dict is applied to it in the same way. Any other value takes the place of what was
  there; so does a dict where there was no dict, as if applied to an empty one.
- `None` removes the setting, as if it had never been there.
- A key with a `+` at its end, such as `"hosts+": ["c"]`, adds the items of a list to the end of the
  list `hosts`, leaving out those that are in it by then. If there is no `hosts` so far, it starts
  empty. If one of the two is not a list, that is a fault.
- If a dict has both `hosts` and `hosts+`, `hosts` is applied first, wherever they stand in the dict.

This holds at every depth. Keys with a `+` never show up in the settings. Dicts inside lists are items
like any others, and are not merged.

## References

A text may refer to another setting: `"http://${db.host}/"`. References are looked up when all
profiles have been applied, in the settings of the profile asked for, whichever profile they were
written in. They work in texts at any depth, also in lists.

- A text that is just one reference has the value of the setting it names, of whatever type.
- Inside a longer text, texts and numbers are put in as they are, booleans as `true` and `false`. A
  list or a dict there is a fault.
- The setting may contain references itself. A path may also lead through a setting that is a
  reference: if `db` is `"${primary}"`, then `db.host` is `primary.host`.
- `$${` stands for a plain `${` and starts no reference. What comes out of a reference or of `$${` is
  never searched for references again.
- A reference to a setting that does not exist is a fault, and so is a setting that needs itself to be
  worked out. A setting may well refer to a neighbour in the same dict.
