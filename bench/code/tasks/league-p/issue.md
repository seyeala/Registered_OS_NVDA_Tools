Two things are wanted.

1. The table is not always the one README.md describes. We have seen: a team listed with more matches
   than it has played after a match was later given as forfeited; a table that was still the old one
   right after points had been taken away; ranks that are wrong below teams that share a place; and
   three or more teams level on points in an order that nobody could explain by the rules, more often
   when one of them had lost points to a deduction. Make the season behave as README.md says.

2. Add a method `Season.withdraw(team)`, for a team that leaves the league during the season.

   - If fewer than half of the team's matches have a result, all its results are struck out: they
     count for nobody any more, and the matches against it are no longer part of the season.
   - Otherwise its results stay, and every match of it that has no result yet is recorded as
     forfeited by it.
   - A forfeited match has a result like any other. A team's matches are two against each other
     team, without those that are no longer part of the season because an earlier team was struck
     out.
   - The withdrawn team stays in the table, in a row with rank `None` that adds up what still counts
     for it. Withdrawn teams come after all others, by name. They are not counted in anybody's rank,
     and are never part of a group of teams that are compared because they are level; but results
     against them that still count do count in the points and goals of the others.
   - `remaining()` no longer lists any match of the team.
   - From then on `play`, `forfeit`, `deduct` and `withdraw` raise `LeagueError` if they name a
     withdrawn team, and nothing is changed. So does `withdraw` for a team that does not exist.
