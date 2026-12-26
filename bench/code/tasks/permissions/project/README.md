# permissions

Who may do what in a tree of folders.

## People

A `Directory` knows users and groups; no two of them have the same name. `join(group, member)` puts a
user or a group into a group, `leave(group, member)` takes it out again. Who is in a group is in
every group that this one is in as well, over any number of steps. Groups may contain each other in
a circle; then whoever is in one of them is in all. Each change counts at once.

## Folders

Folders are named by paths like `/plans/2024`; `/` is the root, which is always there. `add_folder`
needs the folder above to exist. `move_folder(path, new_path)` moves a folder with everything inside
it to a new path, with all statements and seals; other folders are not touched. The new path must
not exist yet, the folder above it must, and it cannot be inside the folder that is moved. The root
cannot be moved.

## Rights

Rights are names. Three of them build on each other: `manage` includes `write`, and `write` includes
`read`. So whoever is allowed one of them is allowed those it includes, and whoever is denied one of
them is denied those that include it. All other rights, like `share`, stand alone.

## Statements

`Policy(directory, roles)` keeps the folders and the statements about them. `roles` is a dictionary
from role name to a set of rights.

- `grant(path, who, role)` allows a user or a group the rights of a role on a folder.
- `deny(path, who, right)` denies a user or a group one right on a folder.
- `revoke(path, who)` removes all statements about this user or group on this very folder.
- `seal(path)` cuts a folder off from what is stated above it, `unseal(path)` ends that.

`can(user, right, path)` is decided like this:

1. A statement matters if it is about the user or a group the user is in, and allows or denies the
   right that is asked for, directly or as said under Rights.
2. The nearest folder with a statement that matters decides: first the folder itself, then the one
   above it, and so on up to the root.
3. Statements above a sealed folder do not matter for that folder and for what is inside it; those on
   the sealed folder itself do. Only when `manage` is asked for do seals make no difference, so that
   nobody can lock out the managers. (They can unseal the folder, but until then they cannot read it.)
4. If several statements on the deciding folder matter, those about the user go before those about
   groups. Among those that are left a denial goes before a permission.
5. If no statement matters, the answer is no.

`PolicyError` is raised for unknown users, groups, folders and roles, for names and folders that
exist already, for taking out who is not in a group, and for moves that are not possible.
