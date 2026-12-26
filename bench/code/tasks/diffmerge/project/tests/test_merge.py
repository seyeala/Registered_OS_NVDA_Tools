import unittest

from trimerge import MISSING, Conflict, merge


class MergeTest(unittest.TestCase):
    def test_changes_of_different_fields(self):
        result = merge(
            {"7": {"name": "Ada", "city": "Rome"}},
            {"7": {"name": "Ada B.", "city": "Rome"}},
            {"7": {"name": "Ada", "city": "Oslo", "age": 30}},
        )
        self.assertEqual(result.records, {"7": {"name": "Ada B.", "city": "Oslo", "age": 30}})
        self.assertEqual(result.conflicts, [])

    def test_a_conflict(self):
        result = merge({"7": {"age": 1}}, {"7": {"age": 2}}, {"7": {}})
        self.assertEqual(result.records, {"7": {"age": 2}})
        self.assertEqual(result.conflicts, [Conflict("7", "age", 1, 2, MISSING)])

    def test_added_and_deleted_records(self):
        result = merge(
            {"1": {"a": 1}, "2": {"a": 1}, "3": {"a": 1}},
            {"2": {"a": 1}, "3": {"a": 5}, "4": {"a": 4}},
            {"1": {"a": 1}, "2": {"a": 1}, "5": {"a": 5}},
        )
        self.assertEqual(
            result.records, {"2": {"a": 1}, "3": {"a": 5}, "4": {"a": 4}, "5": {"a": 5}}
        )
        self.assertEqual(
            result.conflicts, [Conflict("3", None, {"a": 1}, {"a": 5}, MISSING)]
        )

    def test_lists(self):
        result = merge(
            {"7": {"tags": ["a", "b", "c"]}},
            {"7": {"tags": ["a", "x", "c"]}},
            {"7": {"tags": ["b", "c", "y"]}},
        )
        self.assertEqual(result.records, {"7": {"tags": ["x", "c", "y"]}})


if __name__ == "__main__":
    unittest.main()
