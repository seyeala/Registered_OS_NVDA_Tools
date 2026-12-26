import unittest

from league import LeagueError, Season


class SeasonTest(unittest.TestCase):
    def setUp(self):
        self.season = Season(["Ash", "Birch", "Cedar"])

    def order(self):
        return [(row.rank, row.team, row.points) for row in self.season.table()]

    def test_points(self):
        self.season.play("Ash", "Birch", 2, 0)
        self.season.play("Birch", "Cedar", 1, 1)
        self.assertEqual(self.order(), [(1, "Ash", 3), (2, "Cedar", 1), (3, "Birch", 1)])

    def test_a_result_is_corrected(self):
        self.season.play("Ash", "Birch", 2, 0)
        self.season.play("Ash", "Birch", 0, 1)
        self.assertEqual(self.order()[0], (1, "Birch", 3))
        self.assertEqual(self.season.table()[0].played, 1)

    def test_forfeit(self):
        self.season.forfeit("Ash", "Birch", by="Ash")
        row = self.season.table()[0]
        self.assertEqual((row.team, row.scored, row.conceded, row.won), ("Birch", 3, 0, 1))

    def test_the_match_between_two_level_teams_decides(self):
        self.season.play("Ash", "Birch", 0, 1)
        self.season.play("Ash", "Cedar", 9, 0)
        self.assertEqual([team for _, team, _ in self.order()], ["Birch", "Ash", "Cedar"])

    def test_deduction(self):
        self.season.play("Ash", "Birch", 2, 0)
        self.season.deduct("Ash", 4)
        self.assertEqual(self.order()[-1], (3, "Ash", -1))

    def test_remaining(self):
        self.season.play("Ash", "Birch", 2, 0)
        self.assertEqual(len(self.season.remaining()), 5)
        self.assertEqual(self.season.remaining()[0], ("Ash", "Cedar"))

    def test_mistakes(self):
        for match in (("Ash", "Ash", 1, 0), ("Ash", "Elm", 1, 0), ("Ash", "Birch", -1, 0)):
            with self.assertRaises(LeagueError):
                self.season.play(*match)


if __name__ == "__main__":
    unittest.main()
