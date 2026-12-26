import unittest
from copy import deepcopy

from sift import Query, QueryError, sift


class HiddenTest(unittest.TestCase):
    def found(self, values, text):
        """The values v for which the query is true of {"v": v}."""
        return [record["v"] for record in sift([{"v": value} for value in values], text)]

    def true(self, text, **record):
        return bool(sift([record], text))

    def test_not_is_about_one_thing(self):
        for text, wanted in (
            ("not a = 1 and b = 2", False),
            ("not a = 2 and b = 2", True),
            ("not a = 1 or b = 2", True),
            ("not a = 2 and not b = 3 and a = 5", False),
            ("b = 2 and not a = 1 or a = 1", True),
            ("not not a = 1 and b = 3", False),
            ("NOT (a = 1 And b = 3) aNd b = 2", True),
            ("not(a=1)and b=3 or not b=2", False),
        ):
            self.assertIs(self.true(text, a=1, b=2), wanted, text)

    def test_unequal_is_the_opposite_of_equal(self):
        self.assertTrue(self.true("tags != 'x'", tags=["y", "z"]))
        self.assertFalse(self.true("tags != 'x'", tags=["y", "x"]))
        self.assertTrue(self.true("tags != 'x'", tags=[]))
        self.assertFalse(self.true("not tags != 'x'", tags=[]))
        self.assertFalse(self.true("tags = null", tags=[]))
        self.assertTrue(self.true("a != 1"))
        self.assertFalse(self.true("a.b != null", a=3))

    def test_a_boolean_is_no_number(self):
        values = [1, True, 0, False, 1.0, "1", None, [True], [1]]
        self.assertEqual(
            [repr(v) for v in self.found(values, "v = 1")], ["1", "1.0", "[1]"]
        )
        self.assertEqual([repr(v) for v in self.found(values, "v = true")], ["True", "[True]"])
        self.assertEqual(
            [repr(v) for v in self.found(values, "v != 0")],
            ["1", "True", "False", "1.0", "'1'", "None", "[True]", "[1]"],
        )
        self.assertEqual([repr(v) for v in self.found(values, "v >= 0")], ["1", "0", "1.0", "[1]"])
        self.assertEqual(self.found(values, "v >= false or v <= true or v <= null"), [])

    def test_what_is_in_a_string_counts(self):
        records = [{"v": "New York"}, {"v": "New  York"}, {"v": "new york"}, {"v": "New\tYork"}]
        for record in records:
            self.assertEqual(sift(records, f"v = '{record['v']}'"), [record])
            self.assertEqual(sift(records, f"v   =  '{record['v']}' "), [record])
        self.assertTrue(self.true(r"v = 'it\'s \\ \" and'", v="it's \\ \" and"))

    def test_in(self):
        values = [1, 2, True, "1", None, [3, 2], []]
        self.assertEqual(self.found(values, "v in (1, 2.0)"), [1, 2, [3, 2]])
        self.assertEqual(self.found(values, "v IN(null,'1')"), ["1", None])
        self.assertEqual(self.found(values, "v not in (1, 2)"), [True, "1", None, []])
        self.assertEqual(self.found(values, "not v not in (1, 2) and v != 2"), [1])
        self.assertEqual(self.found(values, "not v in (1) and v in (2, 1)"), [2, [3, 2]])

    def test_between(self):
        values = [1, 2, 3, 4, True, "b", None, [0, 9], [9, 3]]
        self.assertEqual(self.found(values, "v between 2 and 3"), [2, 3, [9, 3]])
        self.assertEqual(self.found(values, "v between 3 and 2"), [])
        self.assertEqual(
            self.found(values, "v not between 2 and 3"), [1, 4, True, "b", None, [0, 9]]
        )
        self.assertEqual(self.found(values, "v between 'a' and 'b'"), ["b"])
        self.assertEqual(self.found(values, "v between 'a' and 3 or v between null and null"), [])
        self.assertEqual(
            self.found(values, "v = 4 or v between 1 and 3 and v != 2 and not v BETWEEN 3 AND 9"),
            [1, 4],
        )

    def test_order_by_several_fields(self):
        records = [
            {"id": i, "a": a, "b": {"c": c}}
            for i, (a, c) in enumerate([(1, "x"), (2, "y"), (1, "y"), (2, "x"), (1, "x"), (2, "y")])
        ]
        for text, wanted in (
            ("order by a", [0, 2, 4, 1, 3, 5]),
            ("order by a desc", [1, 3, 5, 0, 2, 4]),
            ("ORDER BY a DESC, b.c", [3, 1, 5, 0, 4, 2]),
            ("order by b.c desc, a asc", [2, 1, 5, 0, 4, 3]),
            ("id > 1 and a = 1 or a = 2 order by b.c, a desc", [3, 4, 1, 5, 2]),
            ("order by nothing desc", [0, 1, 2, 3, 4, 5]),
        ):
            before = deepcopy(records)
            self.assertEqual([record["id"] for record in sift(records, text)], wanted, text)
            self.assertEqual(records, before)

    def test_order_of_mixed_values(self):
        values = [None, "b", True, 2, [1], "B", False, 1.5, {"x": 1}, -1, "a"]
        last = [None, [1], {"x": 1}]
        up = [-1, 1.5, 2, "B", "a", "b", False, True]
        self.assertEqual(repr(self.found(values, "order by v")), repr(up + last))
        self.assertEqual(repr(self.found(values, "order by v desc")), repr(up[::-1] + last))
        records = [{"i": 1}, {"v": 1, "i": 0}, {"v": [2], "i": 3}, {"v": None, "i": 2}]
        self.assertEqual(
            [r["i"] for r in sift(records, "order by v desc, i desc")], [0, 3, 2, 1]
        )

    def test_new_words_as_field_names(self):
        record = {"order": 3, "in": 2, "by": 1, "between": 5, "asc": 0, "desc": 7}
        for text in (
            "order = 3 and in in (1, 2) order by order desc, by",
            "between between 4 and 6 and by = 1",
            "in not in (3) and not order in (4)",
            "asc = 0 or desc = 0",
            "desc=7 order by desc desc, asc asc, order",
            "order between 3 and 3 order by by",
            "(order = 3)",
        ):
            self.assertTrue(self.true(text, **record), text)
        records = [{"desc": 1, "by": 1}, {"desc": 2, "by": 1}]
        self.assertEqual(sift(records, "order by desc desc"), records[::-1])
        self.assertEqual(sift(records, "Order By by, desc DESC"), records[::-1])

    def test_errors_and_their_places(self):
        for text, position in (
            ("a in ()", 6),
            ("a in (1, )", 9),
            ("a in (1 2)", 8),
            ("a in 1", 5),
            ("a in (1", 7),
            ("a not = 1", 6),
            ("a between 1", 11),
            ("a between 1 or 2", 12),
            ("a between 1 and b", 16),
            ("a = 1 order by", 14),
            ("a = 1 order by a,", 17),
            ("a = 1 order by a b", 17),
            ("a = 1 order by a asc desc", 21),
            ("order by a = 1", 11),
            ("a = 1 and order by a", 16),
            ("(a = 1 order by a)", 7),
            ("order by not", 9),
            ("a = 1,", 5),
            ("a = 'x\\n'", 6),
        ):
            with self.assertRaises(QueryError, msg=text) as caught:
                Query(text)
            self.assertEqual(caught.exception.position, position, text)

    def test_a_query_is_not_changed_by_others(self):
        first = Query("v > 1 order by v")
        Query("v > 1  order by v desc")
        Query("v > 2")
        records = [{"v": 3}, {"v": 1}, {"v": 2}]
        self.assertEqual(first.run(records), [{"v": 2}, {"v": 3}])
        self.assertEqual(first.run(records[:2]), [{"v": 3}])


if __name__ == "__main__":
    unittest.main()
