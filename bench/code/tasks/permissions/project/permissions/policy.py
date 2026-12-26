"""The policy: statements about folders and what follows from them."""

from .errors import PolicyError
from .rights import Statement
from .tree import Tree


class Policy:
    def __init__(self, directory, roles):
        self._people = directory
        self._roles = {name: frozenset(rights) for name, rights in roles.items()}
        self._tree = Tree()
        self._statements = {}  # path -> statements made on it
        self._sealed = set()

    # -- folders --------------------------------------------------------------

    def add_folder(self, path):
        self._tree.add(path)

    def move_folder(self, path, new_path):
        moved = self._tree.move(path, new_path)
        self._statements = {moved.get(p, p): made for p, made in self._statements.items()}
        self._sealed = {moved.get(p, p) for p in self._sealed}

    def seal(self, path):
        self._tree.check(path)
        self._sealed.add(path)

    def unseal(self, path):
        self._tree.check(path)
        self._sealed.discard(path)

    # -- statements -----------------------------------------------------------

    def grant(self, path, who, role):
        if role not in self._roles:
            raise PolicyError(f"no role {role!r}")
        self._state(path, Statement(who, True, self._roles[role]))

    def deny(self, path, who, right):
        self._state(path, Statement(who, False, frozenset({right})))

    def revoke(self, path, who):
        self._tree.check(path)
        self._people.check(who)
        kept = [made for made in self._statements.get(path, ()) if made.who != who]
        self._statements[path] = kept

    def _state(self, path, statement):
        self._tree.check(path)
        self._people.check(statement.who)
        self._statements.setdefault(path, []).append(statement)

    # -- answers --------------------------------------------------------------

    def can(self, user, right, path):
        if not self._people.is_user(user):
            raise PolicyError(f"no user {user!r}")
        groups = self._people.groups_of(user)
        for folder in self._tree.way_up(path):
            made = [s for s in self._statements.get(folder, ()) if s.matters_for(right)]
            for deciding in (
                [s for s in made if s.who == user], [s for s in made if s.who in groups]
            ):
                if deciding:
                    return all(s.allows for s in deciding)
            if folder in self._sealed:
                break
        return False
