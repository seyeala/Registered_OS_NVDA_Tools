"""A season: its results and its table."""

from .model import LeagueError, Match, Row, Rules
from .ranking import rank
from .tally import tally


class Season:
    def __init__(self, teams, rules=Rules()):
        self._teams = list(teams)
        self._rules = rules
        self._results = {}
        self._deductions = {}
        self._withdrawn = set()
        self._struck = set()
        self._table = None

    def play(self, home, away, home_goals, away_goals):
        self._check(home, away)
        if home_goals < 0 or away_goals < 0:
            raise LeagueError("goals cannot be negative")
        self._results[home, away] = Match(home, away, home_goals, away_goals)
        self._table = None

    def forfeit(self, home, away, by):
        self._check(home, away)
        if by not in (home, away):
            raise LeagueError(f"{by!r} does not play in this match")
        goals = self._rules.forfeit
        self._results[home, away] = (
            Match(home, away, 0, goals) if by == home else Match(home, away, goals, 0)
        )
        self._table = None

    def deduct(self, team, points):
        self._known(team)
        if points < 1:
            raise LeagueError("a deduction takes at least one point")
        self._deductions[team] = self._deductions.get(team, 0) + points
        self._table = None

    def withdraw(self, team):
        self._known(team)
        others = [t for t in self._teams if t != team and t not in self._struck]
        matches = [pair for other in others for pair in ((team, other), (other, team))]
        done = [pair for pair in matches if pair in self._results]
        if 2 * len(done) < len(matches):
            for pair in done:
                del self._results[pair]
            self._struck.add(team)
        else:
            goals = self._rules.forfeit
            for home, away in matches:
                lost = Match(home, away, *((0, goals) if home == team else (goals, 0)))
                self._results.setdefault((home, away), lost)
        self._withdrawn.add(team)
        self._table = None

    def remaining(self):
        return [
            (home, away)
            for home in self._teams
            for away in self._teams
            if home != away
            and (home, away) not in self._results
            and not self._withdrawn & {home, away}
        ]

    def table(self):
        if self._table is None:
            self._table = self._make_table()
        return list(self._table)

    def _make_table(self):
        matches = list(self._results.values())
        total = tally(self._teams, matches, self._rules, self._deductions)
        active = [team for team in self._teams if team not in self._withdrawn]
        places = []
        for group in rank(active, total, matches, self._rules):
            place = len(places) + 1
            places += [(place, team) for team in group]
        places += [(None, team) for team in sorted(self._withdrawn)]
        rows = []
        for place, team in places:
            t = total[team]
            rows.append(
                Row(place, team, t.played, t.won, t.drawn, t.lost, t.scored, t.conceded, t.points)
            )
        return rows

    def _known(self, team):
        if team not in self._teams:
            raise LeagueError(f"no team {team!r}")
        if team in self._withdrawn:
            raise LeagueError(f"{team} has withdrawn")

    def _check(self, home, away):
        self._known(home)
        self._known(away)
        if home == away:
            raise LeagueError("a team cannot play against itself")
