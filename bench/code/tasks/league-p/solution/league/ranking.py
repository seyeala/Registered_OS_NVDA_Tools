"""The order of the teams."""

from itertools import groupby

from .tally import tally


def groups(teams, key):
    """The teams in lists of equal key, highest key first."""
    ordered = sorted(teams, key=key, reverse=True)
    return [list(group) for _, group in groupby(ordered, key=key)]


def rank(teams, total, matches, rules):
    """Lists of teams that share a rank, best first; total has their tallies over the season."""

    def separate(level):
        # Deductions count for the points of the season only, not between level teams.
        among = tally(level, matches, rules, {})
        parts = groups(
            level, lambda t: (among[t].points, among[t].difference, among[t].scored)
        )
        if len(parts) == 1:
            return groups(level, lambda t: (total[t].difference, total[t].scored))
        return [group for part in parts for group in separate(part)]

    return [
        sorted(group)
        for level in groups(teams, lambda t: total[t].points)
        for group in separate(level)
    ]
