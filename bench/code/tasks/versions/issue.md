Since more teams put their packages into the index, `resolve` cannot be relied on. Sometimes it raises
`PinError` although I can write down versions that fit together, sometimes packages show up in the
result that nothing in it needs, sometimes it is not the best result that comes out. Some of it
seems to come from versions and ranges: a team at `rc.10` still gets `rc.9`, another that wants
`^0.3` got `0.5`, and a package that was added a moment ago was not seen. Go through all of it and
make it do what README.md says.

Also new: `resolve(index, wants, locked=None)`. `locked` is a dict of names and version texts, what we
use today, and we want to move away from it as little as possible:

- Of all right results, those are best in which the greatest number of packages have exactly their
  locked version. Only among these it is decided as README.md says.
- A locked package that is neither wanted nor needed is still not in the result, and a locked version
  that does not fit is no error; another one is picked then.
- A withdrawn version may be in the result if it is the locked version of that package. It is then
  picked and compared like any other version.
- A locked version that is not in the index at all counts for nothing.

What `versions` returns does not depend on any of this.
