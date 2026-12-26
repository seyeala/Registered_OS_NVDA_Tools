import unittest
from copy import deepcopy

import trimerge
from trimerge import MISSING, Conflict, MergeError, merge


def one(base, ours, theirs, **more):
    """Merge a single field; MISSING where there is none."""
    sides = ({"r": {} if v is MISSING else {"f": v}} for v in (base, ours, theirs))
    result = merge(*sides, **more)
    return result.records["r"].get("f", MISSING), len(result.conflicts)


class HiddenTest(unittest.TestCase):
    def check(self, got, wanted):
        # 1 == 1.0 == True, but not when written down.
        self.assertEqual(repr(got), repr(wanted))

    def test_a_list_only_one_side_changed(self):
        self.check(one([1, 2, 3], [1, 2, 3], [3, 1, 2]), ([3, 1, 2], 0))
        self.check(one([1, 2, 3], [3, 4, 1], [1, 2, 3]), ([3, 4, 1], 0))
        self.check(one(["a", "b"], ["a", "b"], ["x", "b", "a"]), (["x", "b", "a"], 0))
        self.check(one(["a"], ["a"], MISSING), (MISSING, 0))

    def test_a_list_both_changed(self):
        self.check(one([1, 2, 3, 4], [4, 9, 2, 1], [8, 1, 9, 3, 4, 7]), ([4, 9, 1, 8, 7], 0))
        self.check(one(MISSING, ["a", "b"], ["c", "b", "d"]), (["a", "b", "c", "d"], 0))
        self.check(one([1, 2], [2, 1], [2, 1]), ([2, 1], 0))
        self.check(one([1], [], []), ([], 0))
        self.check(one("a", ["a"], ["b"]), (["a"], 1))
        self.check(one(None, ["a"], ["b"]), (["a"], 1))
        self.check(one(["a"], ["a", "b"], MISSING), (["a", "b"], 1))
        self.check(one(["a"], MISSING, []), (MISSING, 1))

    def test_types_matter(self):
        self.check(one(1, True, 1), (True, 0))
        self.check(one(1, 1.0, True), (1.0, 1))
        self.check(one([1, 0], [1, 0], [True, 0]), ([True, 0], 0))
        self.check(one([1], [1, False], [1, 0]), ([1, False, 0], 0))
        self.check(one([1, 2], [2, 1], [True, 2]), ([2, True], 0))
        records = merge({"r": {"f": 1}}, {"r": {"f": True}}, {}).records
        self.check(records, {"r": {"f": True}})
        self.assertEqual(merge({"r": {"f": [1]}}, {}, {"r": {"f": [1.0]}}).conflicts[0].field, None)

    def test_none_and_nothing(self):
        self.check(one(None, None, MISSING), (MISSING, 0))
        self.check(one(MISSING, None, MISSING), (None, 0))
        self.check(one(1, None, MISSING), (None, 1))
        result = merge({"a": {}, "b": {}}, {"a": {}, "c": {}, "d": {}}, {"a": {}, "b": {}, "d": {}})
        self.assertEqual(result.records, {"a": {}, "c": {}, "d": {}})
        self.assertEqual(result.conflicts, [])
        result = merge({"a": {"x": 1}}, {}, {"a": {}})
        self.assertEqual(result.records, {"a": {}})
        self.assertEqual(result.conflicts, [Conflict("a", None, {"x": 1}, MISSING, {})])

    def test_order_of_conflicts(self):
        base = {"b": {"z": 0, "y": 0, "x": 0}, "a": {"q": 0}}
        ours = {"b": {"z": 1, "y": 1, "x": 1}}
        theirs = {"b": {"z": 2, "y": 2, "x": 2, "w": 2}, "a": {"q": 1, "p": 1}, "0": {"m": 1}}
        ours["0"] = {"n": 1, "m": 2}
        found = [(c.id, c.field) for c in merge(base, ours, theirs).conflicts]
        self.assertEqual(found, [("0", "m"), ("a", None), ("b", "x"), ("b", "y"), ("b", "z")])

    def test_tables_stay_as_they_are(self):
        tables = (
            {"1": {"l": [1, 2], "k": [0]}, "2": {"l": [1]}, "4": {"l": [1]}},
            {"1": {"l": [2, 3], "k": [0]}, "3": {"l": [3]}, "4": {"l": 5}},
            {"1": {"l": [1, 4], "k": [0]}, "2": {"l": [1, 2]}, "4": {"l": [1, 6]}},
        )
        before = deepcopy(tables)
        result = merge(*tables)
        self.assertEqual(tables, before)
        self.assertEqual(result.records["1"], {"l": [3, 4], "k": [0]})
        for record in result.records.values():
            for value in record.values():
                if isinstance(value, list):
                    value.append("new")
            record["new"] = 1
        self.assertEqual(tables, before)
        for conflict in result.conflicts:
            for state in (conflict.base, conflict.ours, conflict.theirs):
                if isinstance(state, dict):
                    state["l"].append("newer")
                elif isinstance(state, list):
                    state.append("newer")
        self.assertEqual(tables, before)

    def test_counters(self):
        self.check(one(5, 7, 4, counters=["f"]), (6, 0))
        self.check(one(5, 6, 6, counters=["f"]), (7, 0))
        self.check(one(5, 5, 3, counters=["f"]), (3, 0))
        self.check(one(5, 7, 4, counters=["g"]), (7, 1))
        self.check(one(1, 2, 2), (2, 0))

    def test_counters_that_are_not_counted(self):
        for states, wanted in (
            ((MISSING, 2, 2), (2, 0)),
            ((MISSING, 2, 3), (2, 1)),
            ((5, 6, MISSING), (6, 1)),
            ((5, 5, MISSING), (MISSING, 0)),
            ((1, True, 2), (True, 1)),
            ((1, 2.0, 1), (2.0, 0)),
            ((1.0, 2.0, 3.0), (2.0, 1)),
            ((["a"], ["a", "b"], ["c", "a"]), (["a", "b", "c"], 0)),
        ):
            self.check(one(*states, counters=("f",)), wanted)
        result = merge({"r": {"f": 1}}, {"r": {"f": 2}}, {}, counters=("f",))
        self.assertEqual(result.conflicts, [Conflict("r", None, {"f": 1}, {"f": 2}, MISSING)])

    def conflicts(self):
        return merge(
            {"1": {"a": 1, "b": [1], "c": 1}, "2": {"x": [1]}, "3": {"x": 1}},
            {"1": {"a": 2, "b": 2, "d": 0}, "2": {"x": [2]}},
            {"1": {"b": [3], "c": 3, "d": 0}, "3": {"x": [3]}},
        )

    def test_resolve(self):
        result = self.conflicts()
        self.assertEqual(
            [(c.id, c.field) for c in result.conflicts],
            [("1", "a"), ("1", "b"), ("1", "c"), ("2", None), ("3", None)],
        )
        before = deepcopy(result)
        new = trimerge.resolve(
            result, {("3", None): "base", ("1", "c"): "theirs", ("1", "a"): "theirs"}
        )
        self.assertEqual(
            new.records, {"1": {"b": 2, "c": 3, "d": 0}, "2": {"x": [2]}, "3": {"x": 1}}
        )
        self.assertEqual(new.conflicts, [before.conflicts[1], before.conflicts[3]])
        self.assertEqual(result, before)
        last = trimerge.resolve(new, {("2", None): "theirs", ("1", "b"): "base"})
        self.assertEqual(last.records, {"1": {"b": [1], "c": 3, "d": 0}, "3": {"x": 1}})
        self.assertEqual(last.conflicts, [])
        kept = trimerge.resolve(result, {("1", "c"): "ours", ("3", None): "ours"})
        self.assertEqual(kept.records, {"1": {"a": 2, "b": 2, "d": 0}, "2": {"x": [2]}})

    def test_resolve_refuses(self):
        result = self.conflicts()
        before = deepcopy(result)
        for choices in (
            {("1", "a"): "theirs", ("1", "d"): "ours"},
            {("1", "a"): "theirs", ("1", None): "ours"},
            {("2", "x"): "ours"},
            {("1", "a"): "mine"},
            {("1", "a"): "id"},
        ):
            with self.assertRaises(MergeError):
                trimerge.resolve(result, choices)
        self.assertEqual(result, before)
        self.assertEqual(trimerge.resolve(result, {}), before)

    def test_resolved_results_share_nothing(self):
        result = self.conflicts()
        before = deepcopy(result)
        new = trimerge.resolve(result, {("1", "b"): "theirs", ("3", None): "theirs"})
        copy = deepcopy(new.conflicts)
        new.records["1"]["b"].append("new")
        new.records["2"]["x"].append("new")
        new.records["3"]["x"].append("new")
        self.assertEqual(new.conflicts, copy)
        self.assertEqual(result, before)


if __name__ == "__main__":
    unittest.main()
