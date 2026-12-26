import itertools
import random
import unittest

from pins import Index, PinError, Range, Version, resolve


def index_of(packages, withdrawn=()):
    index = Index()
    for (name, version), needs in packages.items():
        index.add(name, version, needs)
    for name, version in withdrawn:
        index.withdraw(name, version)
    return index


def right_results(packages, withdrawn, wants, locked):
    """All right results, by trying every choice of packages and versions."""
    names = sorted({name for name, _ in packages})
    choices = []
    for name in names:
        there = [
            v
            for n, v in packages
            if n == name and ((n, v) not in withdrawn or locked.get(n) == v)
        ]
        choices.append([None, *there])
    for choice in itertools.product(*choices):
        picked = {n: v for n, v in zip(names, choice) if v is not None}
        reached, todo, good = set(), [wants], True
        while todo and good:
            for name, text in todo.pop().items():
                if name not in picked or not Range.parse(text).accepts(Version.parse(picked[name])):
                    good = False
                    break
                if name not in reached:
                    reached.add(name)
                    todo.append(packages[name, picked[name]])
        if good and reached == set(picked):
            yield picked


def best_result(packages, withdrawn, wants, locked):
    others = sorted({name for name, _ in packages} - set(wants))

    def rank(picked):
        kept = sum(locked.get(name) == version for name, version in picked.items())
        order = []
        for name in [*wants, *others]:
            # Not to have it is best, then the newest.
            order.append((name not in picked, Version.parse(picked.get(name, "0"))))
        return kept, order

    return max(right_results(packages, withdrawn, wants, locked), key=rank, default=None)


class HiddenTest(unittest.TestCase):
    def picked(self, index, wants, *more):
        return {name: str(version) for name, version in resolve(index, wants, *more).items()}

    def test_numbers_left_out_are_zero(self):
        self.assertEqual(Version.parse("1.4"), Version.parse("1.4.0"))
        self.assertEqual(len({Version.parse(t) for t in ("2", "2.0", "2.0.0", "2.0-rc.1")}), 2)
        self.assertTrue(Range.parse("==1").accepts(Version.parse("1.0.0")))
        self.assertFalse(Range.parse("!=1.0").accepts(Version.parse("1.0.0")))
        index = index_of({("a", "1.4"): {}})
        with self.assertRaises(PinError):
            index.add("a", "1.4.0")
        index.withdraw("a", "1.4.0")
        self.assertEqual(index.versions("a"), [])

    def test_order_of_pre_releases(self):
        texts = ["1.0-2", "1.0-10", "1.0-10.a", "1.0-a", "1.0-rc", "1.0-rc.9", "1.0-rc.10",
                 "1.0-rc.10.0", "1.0-rc.b", "1.0-rc1", "1.0", "1.0.1-a"]
        versions = [Version.parse(text) for text in texts]
        self.assertEqual(sorted(reversed(versions)), versions)
        self.assertTrue(Range.parse(">1.0-rc.9").accepts(Version.parse("1.0-rc.10")))

    def test_ranges_that_begin_with_zero(self):
        for text, yes, no in (
            ("^0.3.1", ["0.3.1", "0.3.9"], ["0.3.0", "0.4.0", "1.0"]),
            ("^0.0.4", ["0.0.4"], ["0.0.5", "0.1"]),
            ("^0", ["0.0"], ["0.0.1", "0.1"]),
            ("^1.4", ["1.4", "1.9.1"], ["1.3.9", "2.0"]),
            ("^ 10.0", ["10.2"], ["11.0", "1.0"]),
        ):
            for version in yes:
                self.assertTrue(Range.parse(text).accepts(Version.parse(version)), (text, version))
            for version in no:
                self.assertFalse(Range.parse(text).accepts(Version.parse(version)), (text, version))

    def test_pre_releases_need_their_own_alternative(self):
        wanted = Range.parse("^1.0 | >=2.0-rc.2, <2.5")
        for text, answer in (
            ("2.0-rc.1", False), ("2.0-rc.2", True), ("2.0", True), ("2.1-rc.3", False), ("1.5-a", False),
        ):
            self.assertEqual(wanted.accepts(Version.parse(text)), answer, text)
        self.assertFalse(Range.parse("* | ==2.0-rc.5").accepts(Version.parse("2.0-rc.4")))
        self.assertFalse(Range.parse(">=1.0, <3 | ==2.0-b").accepts(Version.parse("2.0-a")))
        self.assertTrue(Range.parse("^0.3-a").accepts(Version.parse("0.3-b")))

    def test_what_is_added_later_is_seen(self):
        index = index_of({("a", "1.0"): {}})
        self.assertEqual(self.picked(index, {"a": "*"}), {"a": "1.0.0"})
        index.add("a", "1.1")
        index.versions("a").clear()
        self.assertEqual(self.picked(index, {"a": "*"}), {"a": "1.1.0"})
        self.assertEqual([str(v) for v in index.versions("a")], ["1.1.0", "1.0.0"])

    def test_dead_ends_leave_nothing_behind(self):
        packages = {
            ("app", "2.0"): {"extra": "*", "gone": "*"},
            ("app", "1.0"): {"lib": "*"},
            ("extra", "1.0"): {},
            ("lib", "1.0"): {},
        }
        self.assertEqual(self.picked(index_of(packages), {"app": "*"}), {"app": "1.0.0", "lib": "1.0.0"})
        packages = {("a", "1.0"): {"b": "*"}, ("b", "2.0"): {"a": ">=2"}, ("b", "1.0"): {"a": "^1.0"}}
        self.assertEqual(self.picked(index_of(packages), {"a": "*"}), {"a": "1.0.0", "b": "1.0.0"})

    def test_wanted_first_then_by_name(self):
        packages = {
            ("x", "1.0"): {"m": "*", "c": "*"},
            ("m", "2.0"): {"c": "<2"},
            ("m", "1.0"): {},
            ("c", "2.0"): {},
            ("c", "1.0"): {},
        }
        index = index_of(packages)
        self.assertEqual(self.picked(index, {"x": "*"}), {"x": "1.0.0", "c": "2.0.0", "m": "1.0.0"})
        for order, m, c in ((("m", "c"), "2.0.0", "1.0.0"), (("c", "m"), "1.0.0", "2.0.0")):
            found = self.picked(index, {name: "*" for name in order})
            self.assertEqual(found, {"m": m, "c": c})
        # Without the package "a" is better, even if "b" is older then.
        packages = {("x", "1"): {"b": "*"}, ("b", "2"): {"a": "*"}, ("b", "1"): {}, ("a", "1"): {}}
        self.assertEqual(self.picked(index_of(packages), {"x": "*"}), {"x": "1.0.0", "b": "1.0.0"})

    def test_locked_versions_are_kept(self):
        packages = {
            ("a", "2.0"): {"b": "^2"},
            ("a", "1.0"): {"b": "*"},
            ("b", "2.0"): {},
            ("b", "1.0"): {},
            ("c", "1.0"): {},
        }
        index = index_of(packages)
        for wants, locked, right in (
            ({"a": "*"}, {"a": "1", "b": "1.0"}, {"a": "1.0.0", "b": "1.0.0"}),
            ({"a": "*"}, {"b": "1.0", "c": "1.0"}, {"a": "1.0.0", "b": "1.0.0"}),
            ({"a": "*"}, {"a": "1.0"}, {"a": "1.0.0", "b": "2.0.0"}),
            ({"a": ">1"}, {"a": "1.0", "b": "1.0"}, {"a": "2.0.0", "b": "2.0.0"}),
            ({"a": "*"}, {"a": "1.5", "d": "3"}, {"a": "2.0.0", "b": "2.0.0"}),
            ({"a": "*"}, {}, {"a": "2.0.0", "b": "2.0.0"}),
        ):
            self.assertEqual(self.picked(index, wants, locked), right, (wants, locked))

    def test_withdrawn_versions(self):
        packages = {
            ("a", "3.0"): {}, ("a", "2.0"): {"b": "*"}, ("a", "1.0"): {},
            ("b", "2.0"): {}, ("b", "1.0"): {},
        }
        index = index_of(packages, [("a", "3.0"), ("b", "2.0"), ("a", "2.0")])
        self.assertEqual(self.picked(index, {"a": "*"}), {"a": "1.0.0"})
        self.assertEqual(self.picked(index, {"a": "*"}, {"a": "2"}), {"a": "2.0.0", "b": "1.0.0"})
        self.assertEqual(
            self.picked(index, {"a": "*"}, {"a": "2.0", "b": "2.0"}), {"a": "2.0.0", "b": "2.0.0"}
        )
        self.assertEqual([str(v) for v in index.versions("a")], ["1.0.0"])
        # Locked, but not to be had: the withdrawn versions are no help.
        with self.assertRaises(PinError):
            resolve(index, {"a": ">=2"}, {"a": "1.0"})

    def test_against_trying_everything(self):
        chance = random.Random(7)
        ranges = ["*", "^1.0", "^2.0", ">=1.1", "<2.0", "==1.0 | >=2.0", "!=1.1"]
        solved = 0
        for _ in range(150):
            packages = {}
            for name in "abcde":
                for version in chance.sample(["1.0.0", "1.1.0", "2.0.0"], chance.randint(1, 3)):
                    needs = chance.sample([n for n in "abcde" if n != name], chance.randint(0, 2))
                    packages[name, version] = {n: chance.choice(ranges) for n in needs}
            withdrawn = chance.sample(sorted(packages), 2)
            wants = {n: chance.choice(ranges) for n in chance.sample("abcde", 2)}
            locked = {n: chance.choice(["1.0.0", "1.1.0", "2.0.0"]) for n in chance.sample("abcde", 3)}
            index = index_of(packages, withdrawn)
            for locks in ({}, locked):
                best = best_result(packages, withdrawn, wants, locks)
                if best is None:
                    with self.assertRaises(PinError):
                        resolve(index, wants, locks)
                else:
                    solved += 1
                    self.assertEqual(self.picked(index, wants, locks), best)
        self.assertGreater(solved, 100)


if __name__ == "__main__":
    unittest.main()
