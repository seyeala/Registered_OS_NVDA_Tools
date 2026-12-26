"""A season: its results and its table."""

from .model import LeagueError, Match, Row, Rules
from .ranking import rank
from .tally import tally


class Season:
    def __init__(self, teams, rules=Rules()):
        self._teams = list(teams)
        self._rules = rules
        self._played = {}
        self._forfeits = {}
        self._deductions = {}
        self._table = None

    def play(self, home, away, home_goals, away_goals):
        self._check(home, away)
        if home_goals < 0 or away_goals < 0:
            raise LeagueError("goals cannot be negative")
        self._played[home, away] = Match(home, away, home_goals, away_goals)
        self._table = None

    def forfeit(self, home, away, by):
        self._check(home, away)
        if by not in (home, away):
            raise LeagueError(f"{by!r} does not play in this match")
        goals = self._rules.forfeit
        self._forfeits[home, away] = (
            Match(home, away, 0, goals) if by == home else Match(home, away, goals, 0)
        )
        self._table = None

    def deduct(self, team, points):
        self._known(team)
        if points < 1:
            raise LeagueError("a deduction takes at least one point")
        self._deductions[team] = self._deductions.get(team, 0) + points

    def remaining(self):
        return [
            (home, away)
            for home in self._teams
            for away in self._teams
            if home != away and (home, away) not in self._played
        ]

    def table(self):
        if self._table is None:
            self._table = self._make_table()
        return list(self._table)

    def _make_table(self):
        matches = [*self._played.values(), *self._forfeits.values()]
        total = tally(self._teams, matches, self._rules, self._deductions)
        rows = []
        for place, group in enumerate(rank(self._teams, matches, self._rules, self._deductions), 1):
            for team in group:
                t = total[team]
                rows.append(
                    Row(place, team, t.played, t.won, t.drawn, t.lost, t.scored, t.conceded, t.points)
                )
        return rows

    def _known(self, team):
        if team not in self._teams:
            raise LeagueError(f"no team {team!r}")

    def _check(self, home, away):
        self._known(home)
        self._known(away)
        if home == away:
            raise LeagueError("a team cannot play against itself")
