"""The things a league is about."""

from dataclasses import dataclass


class LeagueError(Exception):
    """Something that cannot be recorded."""


@dataclass(frozen=True)
class Rules:
    win: int = 3
    draw: int = 1
    forfeit: int = 3


@dataclass(frozen=True)
class Match:
    home: str
    away: str
    home_goals: int
    away_goals: int

    def goals(self, team):
        """Goals scored and conceded by one of the two teams."""
        if team == self.home:
            return self.home_goals, self.away_goals
        return self.away_goals, self.home_goals


@dataclass(frozen=True)
class Row:
    rank: int | None
    team: str
    played: int
    won: int
    drawn: int
    lost: int
    scored: int
    conceded: int
    points: int

    @property
    def difference(self):
        return self.scored - self.conceded
