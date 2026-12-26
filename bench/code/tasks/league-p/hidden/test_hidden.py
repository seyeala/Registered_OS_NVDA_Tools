import unittest

from league import LeagueError, Rules, Season


def season(teams, results, rules=Rules()):
    made = Season(teams, rules)
    for home, away, home_goals, away_goals in results:
        made.play(home, away, home_goals, away_goals)
    return made


def places(made):
    return [(row.rank, row.team) for row in made.table()]


# Between the three, Cedar has five points; Ash and Vale have four, no difference and one goal each.
# Between Ash and Vale alone, Vale has won.
LEVEL = [
    ("Vale", "Ash", 1, 0),
    ("Vale", "Cedar", 0, 0),
    ("Cedar", "Vale", 1, 0),
    ("Ash", "Cedar", 1, 0),
    ("Cedar", "Ash", 0, 0),
]


class HiddenTest(unittest.TestCase):
    def test_a_later_result_replaces_the_earlier(self):
        made = season(["Ash", "Birch"], [("Ash", "Birch", 5, 0)])
        made.forfeit("Ash", "Birch", by="Ash")
        row = made.table()[0]
        self.assertEqual((row.team, row.played, row.points, row.scored), ("Birch", 1, 3, 3))
        self.assertEqual(made.table()[1].scored, 0)
        self.assertEqual(made.remaining(), [("Birch", "Ash")])
        made.play("Ash", "Birch", 2, 2)
        self.assertEqual([(r.played, r.points, r.scored) for r in made.table()], [(1, 1, 2)] * 2)

    def test_a_deduction_shows_at_once(self):
        made = season(["Ash", "Birch"], [("Ash", "Birch", 1, 0)])
        self.assertEqual(places(made), [(1, "Ash"), (2, "Birch")])
        made.deduct("Ash", 2)
        made.deduct("Ash", 2)
        self.assertEqual([(r.team, r.points) for r in made.table()], [("Birch", 0), ("Ash", -1)])

    def test_shared_ranks(self):
        teams = ["Elm", "Birch", "Dogwood", "Cedar", "Ash"]
        made = season(teams, [("Elm", "Ash", 1, 0), ("Birch", "Ash", 1, 0)])
        self.assertEqual(
            places(made), [(1, "Birch"), (1, "Elm"), (3, "Cedar"), (3, "Dogwood"), (5, "Ash")]
        )

    def test_level_teams_are_compared_anew(self):
        results = [*LEVEL, ("Ash", "Dill", 5, 5), ("Vale", "Dill", 0, 0), ("Cedar", "Dill", 0, 1)]
        made = season(["Ash", "Cedar", "Dill", "Vale"], results)
        made.deduct("Dill", 1)
        self.assertEqual([row.points for row in made.table()], [5, 5, 5, 4])
        self.assertEqual(places(made), [(1, "Cedar"), (2, "Vale"), (3, "Ash"), (4, "Dill")])

    def test_deductions_do_not_count_between_level_teams(self):
        # Ash beat Birch and is level with it only because of the deduction.
        made = season(
            ["Ash", "Birch", "Cedar"],
            [("Ash", "Birch", 1, 0), ("Ash", "Cedar", 1, 0), ("Cedar", "Ash", 0, 1),
             ("Birch", "Cedar", 9, 0)],
        )
        made.deduct("Ash", 6)
        self.assertEqual(places(made), [(1, "Ash"), (2, "Birch"), (3, "Cedar")])

    def test_all_matches_decide_when_nothing_else_does(self):
        # The three beat each other in a circle. Cedar is better over all; the other two stay level,
        # for there is no way back to the match between them.
        circle = [("Ash", "Birch", 1, 0), ("Birch", "Cedar", 1, 0), ("Cedar", "Ash", 1, 0)]
        made = season(
            ["Birch", "Ash", "Cedar", "Dill"],
            [*circle, ("Ash", "Dill", 1, 0), ("Birch", "Dill", 1, 0), ("Dill", "Cedar", 0, 4)],
        )
        self.assertEqual(places(made), [(1, "Cedar"), (2, "Ash"), (2, "Birch"), (4, "Dill")])

    def test_an_early_withdrawal_strikes_out(self):
        made = season(["Ash", "Birch", "Cedar"], [("Ash", "Birch", 0, 2), ("Cedar", "Ash", 1, 0)])
        made.play("Birch", "Ash", 1, 1)
        self.assertEqual(made.table()[0].points, 4)
        made.withdraw("Cedar")
        self.assertEqual(made.remaining(), [])
        self.assertEqual(
            [(r.rank, r.team, r.played, r.points, r.conceded) for r in made.table()],
            [(1, "Birch", 2, 4, 1), (2, "Ash", 2, 1, 3), (None, "Cedar", 0, 0, 0)],
        )

    def test_a_late_withdrawal_forfeits(self):
        # Two of its four matches have a result: just half.
        made = season(
            ["Ash", "Birch", "Cedar"], [("Cedar", "Ash", 4, 0)], Rules(win=2, draw=1, forfeit=5)
        )
        made.forfeit("Birch", "Cedar", by="Birch")
        made.withdraw("Cedar")
        self.assertEqual(
            [(r.rank, r.team, r.played, r.won, r.points, r.scored, r.conceded)
             for r in made.table()],
            [(1, "Ash", 2, 1, 2, 5, 4), (2, "Birch", 2, 1, 2, 5, 5), (None, "Cedar", 4, 2, 4, 9, 10)],
        )
        self.assertEqual(made.remaining(), [("Ash", "Birch"), ("Birch", "Ash")])

    def test_withdrawn_teams_are_outside_the_ranking(self):
        made = season(
            ["Ash", "Birch", "Cedar"],
            [("Cedar", "Ash", 0, 9), ("Birch", "Cedar", 0, 1), ("Birch", "Ash", 1, 0)],
        )
        made.deduct("Ash", 3)
        made.deduct("Birch", 3)
        made.withdraw("Cedar")
        # All have three points. Between Ash and Birch alone, Birch is better; with Cedar, Ash.
        self.assertEqual([row.points for row in made.table()], [3, 3, 3])
        self.assertEqual(places(made), [(1, "Birch"), (2, "Ash"), (None, "Cedar")])

    def test_two_withdrawn_teams(self):
        made = season(
            ["Zinnia", "Ash", "Cedar", "Birch"],
            [("Cedar", "Ash", 1, 0), ("Cedar", "Birch", 2, 0), ("Zinnia", "Cedar", 0, 3),
             ("Ash", "Birch", 0, 1)],
        )
        made.withdraw("Cedar")
        # With the match that Cedar has forfeited, Birch has results in three of six.
        made.withdraw("Birch")
        self.assertEqual(
            [(row.rank, row.team, row.points) for row in made.table()],
            [(1, "Zinnia", 9), (2, "Ash", 6), (None, "Birch", 6), (None, "Cedar", 9)],
        )
        self.assertEqual(made.remaining(), [("Zinnia", "Ash"), ("Ash", "Zinnia")])

    def test_half_is_counted_without_struck_out_teams(self):
        made = season(
            ["Ash", "Birch", "Cedar", "Dill"], [("Ash", "Birch", 2, 0), ("Ash", "Cedar", 1, 0)]
        )
        made.withdraw("Dill")
        made.withdraw("Ash")
        # Ash had results in two of the four matches that were left to it.
        rows = {r.team: r for r in made.table()}
        self.assertEqual((rows["Ash"].played, rows["Ash"].won, rows["Ash"].points), (4, 2, 6))
        self.assertEqual((rows["Birch"].played, rows["Birch"].points), (2, 3))
        self.assertEqual(rows["Dill"].played, 0)
        made.withdraw("Birch")
        rows = {r.team: r for r in made.table()}
        self.assertEqual((rows["Birch"].played, rows["Cedar"].points), (4, 9))

    def test_a_withdrawn_team_takes_part_no_more(self):
        made = season(["Ash", "Birch", "Cedar"], [("Ash", "Birch", 2, 0)])
        made.withdraw("Birch")
        before = made.table()
        for action in (
            lambda: made.play("Birch", "Cedar", 1, 0),
            lambda: made.play("Cedar", "Birch", 1, 0),
            lambda: made.forfeit("Ash", "Birch", by="Ash"),
            lambda: made.deduct("Birch", 1),
            lambda: made.withdraw("Birch"),
            lambda: made.withdraw("Elm"),
        ):
            with self.assertRaises(LeagueError):
                action()
        self.assertEqual(made.table(), before)
        self.assertEqual(made.remaining(), [("Ash", "Cedar"), ("Cedar", "Ash")])


if __name__ == "__main__":
    unittest.main()
