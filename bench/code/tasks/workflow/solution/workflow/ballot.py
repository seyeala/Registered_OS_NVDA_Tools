"""The approvals collected for one document."""


class Ballot:
    def __init__(self, given=()):
        self._given = {name: list(votes) for name, votes in dict(given).items()}

    def copy(self):
        return Ballot(self._given)

    def add(self, step, user, role):
        self._given.setdefault(step.name, []).append((user, role))

    def has(self, step, user):
        return any(user == other for other, _ in self._given.get(step.name, ()))

    def missing(self, step):
        """Role -> number of approvals still wanted, for roles that have any left."""
        roles = [role for _, role in self._given.get(step.name, ())]
        left = {role: number - roles.count(role) for role, number in step.needs.items()}
        return {role: number for role, number in left.items() if number > 0}

    def clear(self):
        self._given.clear()
