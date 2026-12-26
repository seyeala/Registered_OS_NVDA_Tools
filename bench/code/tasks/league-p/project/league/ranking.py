"""The order of the teams."""

from itertools import groupby

from .tally import tally


def groups(teams, key):
    """The teams in lists of equal key, highest key first."""
    ordered = sorted(teams, key=key, reverse=True)
    return [list(group) for _, group in groupby(ordered, key=key)]


def rank(teams, matches, rules, deductions):
    """Lists of teams that share a rank, best first."""
    total = tally(teams, matches, rules, deductions)

    def direct(level):
        among = tally(level, matches, rules, deductions)
        return groups(
            level, lambda t: (among[t].points, among[t].difference, among[t].scored)
        )

    out = []
    for level in groups(teams, lambda t: total[t].points):
        for still in direct(level):
            out += groups(still, lambda t: (total[t].difference, total[t].scored))
    return [sorted(group) for group in out]
