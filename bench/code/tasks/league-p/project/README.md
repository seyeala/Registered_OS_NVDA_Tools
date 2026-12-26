# league

The table of a sports league. Every team plays every other team twice, once at home and once away.

## Results

- `Season(teams, rules=Rules())` starts a season of the named teams.
- `Season.play(home, away, home_goals, away_goals)` records a result.
- `Season.forfeit(home, away, by)` records that the team `by`, one of the two, forfeited the match.
  It counts as a match lost by `by` with no goals against `Rules.forfeit` goals.
- There is one result for each pair of home team and away team. Recording another, by `play` or by
  `forfeit`, puts it in the place of the earlier one.
- `Season.deduct(team, points)` takes points away from a team, at least one. Deductions of a team
  add up, and its points may fall below zero.
- `Season.remaining()` lists the matches without a result as `(home, away)`, by home team and then
  away team, both in the order in which the teams were given.
- A team that does not exist, a match of a team against itself, negative goals, a deduction below
  one and a `by` that does not play in the match raise `LeagueError`, and nothing is changed.

## The table

`Season.table()` gives one `Row` for each team, best first. A win gives `Rules.win` points, a draw
`Rules.draw`, a defeat none; deductions are then taken off. The order is made like this:

1. More points are better.
2. Teams level on points are compared by the matches between them alone: points won in these matches
   (deductions play no part here), then goal difference in them, then goals scored in them.
3. If step 2 puts some of them apart but leaves others level, each group that is still level is
   compared by step 2 again, now by the matches between the teams of that smaller group alone, and
   so on.
4. A group of which step 2 puts no two teams apart is ordered by goal difference in all matches,
   then by goals scored in all matches. There is no way back to step 2 from here.
5. Teams that are level even then share a rank and are listed by name. The rank of a team is one more
   than the number of teams that are better: two teams in first place are followed by a third.
