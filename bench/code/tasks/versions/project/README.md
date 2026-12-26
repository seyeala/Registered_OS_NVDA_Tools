# pins

Picks versions of packages that fit together.

## Versions

`Version.parse(text)` reads one to three whole numbers joined by dots, and optionally `-` and a
pre-release: words of letters and digits joined by dots, like `1.4.0-rc.2`. Anything else raises
`PinError`.

- Numbers left out are zero: `1.4` and `1.4.0` are the same version, equal in every respect.
- Versions are ordered by their three numbers. A pre-release comes before the version without one.
  Two pre-releases of the same version are compared word by word: words of digits only are compared
  as numbers and come before other words, which are compared as text. If all words of the shorter one
  are the same, the shorter one comes first.

## Ranges

`Range.parse(text)` reads alternatives joined by `|`, each of them one or more terms joined by
commas. Spaces do not matter. `Range.accepts(version)` is true if at least one alternative accepts the
version, which it does if the version meets all of its terms:

- `*`: every version.
- `==V`, `!=V`, `>=V`, `>V`, `<=V`, `<V`: as the order of versions says.
- `~V`: `V` or later, with the first two numbers of `V`.
- `^V`: `V` or later, with the same numbers as `V` up to and including the first that is not zero (all
  three, if all are zero). So `^1.4` accepts `1.9` but not `2.0`, and `^0.3.1` accepts `0.3.7` but not
  `0.4`.

A pre-release needs more: an alternative accepts it only if one of the terms of this same alternative
names a pre-release of the same three numbers. So `>=1.0` does not accept `2.0-rc.1`, and `>=2.0-rc.1`
accepts `2.0-rc.2` but not `2.1-rc.1`.

## The index

- `Index.add(name, version, needs)` adds a version of a package. `needs` maps names of other packages
  to the ranges it works with. Adding the same version again raises `PinError`.
- `Index.withdraw(name, version)` marks a version as withdrawn, `PinError` if there is none.
- `Index.versions(name)` lists the versions of a package that are not withdrawn, newest first; none
  for an unknown package.
- `Index.needs(name, version)` gives the needs of a version, withdrawn or not.

## Picking

`resolve(index, wants)` gets a dict of names and ranges and returns a dict of names and `Version`s, one
version per package. A result is right if

- every wanted package is in it, with a version that its range accepts,
- for every package in it, everything the picked version needs is in it too, with a version that the
  range accepts (packages may need each other),
- nothing else is in it: every package is wanted or needed by the picked version of another one that
  is itself there for such a reason,
- no version in it is withdrawn.

If there are several right results, the best is returned. To compare two, go through the wanted
packages in the order of `wants`, then through all others by name. The first package in which they
differ decides: the newer version is better, and not having the package is better than having it. If
there is no right result, `PinError` is raised.
