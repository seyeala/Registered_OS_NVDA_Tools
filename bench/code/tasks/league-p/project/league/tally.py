"""Adding up results."""

from dataclasses import dataclass


@dataclass
class Tally:
    played: int = 0
    won: int = 0
    drawn: int = 0
    lost: int = 0
    scored: int = 0
    conceded: int = 0
    points: int = 0

    @property
    def difference(self):
        return self.scored - self.conceded

    def add(self, scored, conceded, rules):
        self.played += 1
        self.scored += scored
        self.conceded += conceded
        if scored > conceded:
            self.won += 1
            self.points += rules.win
        elif scored == conceded:
            self.drawn += 1
            self.points += rules.draw
        else:
            self.lost += 1


def tally(teams, matches, rules, deductions):
    """Team -> its Tally over the matches in which both teams are among the given ones."""
    out = {team: Tally(points=-deductions.get(team, 0)) for team in teams}
    for match in matches:
        if match.home in out and match.away in out:
            for team in (match.home, match.away):
                out[team].add(*match.goals(team), rules)
    return out
