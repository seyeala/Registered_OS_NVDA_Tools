"""Users and the groups they are in."""

from .errors import PolicyError


class Directory:
    def __init__(self):
        self._users = set()
        self._groups = {}  # name -> direct members
        self._found = {}  # name -> all groups it is in

    def add_user(self, name):
        self._new(name)
        self._users.add(name)

    def add_group(self, name):
        self._new(name)
        self._groups[name] = set()

    def join(self, group, member):
        self._members(group)
        self.check(member)
        self._groups[group].add(member)
        self._found.pop(member, None)

    def leave(self, group, member):
        if member not in self._members(group):
            raise PolicyError(f"{member} is not in {group}")
        self._groups[group].remove(member)
        self._found.pop(member, None)

    def is_user(self, name):
        return name in self._users

    def check(self, name):
        if name not in self._users and name not in self._groups:
            raise PolicyError(f"nobody is called {name!r}")

    def groups_of(self, name):
        """All groups that a user or group is in, directly or through others."""
        self.check(name)
        if name not in self._found:
            found, new = set(), [name]
            while new:
                inner = new.pop()
                for group, members in self._groups.items():
                    if inner in members and group not in found:
                        found.add(group)
                        new.append(group)
            self._found[name] = frozenset(found)
        return self._found[name]

    def _members(self, group):
        if group not in self._groups:
            raise PolicyError(f"no group {group!r}")
        return self._groups[group]

    def _new(self, name):
        if name in self._users or name in self._groups:
            raise PolicyError(f"{name} exists")
