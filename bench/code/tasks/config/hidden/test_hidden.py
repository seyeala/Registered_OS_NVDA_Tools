import unittest
from copy import deepcopy

import layers
from layers import Config, ConfigError


def config(**profiles):
    """name=values or name=(values, extends)"""
    made = Config()
    for name, given in profiles.items():
        made.define(name, *(given if isinstance(given, tuple) else (given,)))
    return made


class HiddenTest(unittest.TestCase):
    def fault(self, made, name, path):
        with self.assertRaises(ConfigError):
            made.get(name, path)

    def test_profiles_do_not_change_each_other(self):
        base = {"hosts": ["a"], "db": {"tags": ["x"], "opt": {"n": 1}}}
        child = {"hosts+": ["b"], "db": {"tags+": ["y"], "opt": {"m": 2}}, "own": [[1]]}
        kept = deepcopy((base, child))
        made = config(base=base, child=(child, ["base"]))
        wanted = {"hosts": ["a", "b"], "db": {"tags": ["x", "y"], "opt": {"n": 1, "m": 2}},
                  "own": [[1]]}
        for _ in range(2):
            result = made.all("child")
            self.assertEqual(result, wanted)
            self.assertEqual(made.all("base"), kept[0])
            result["db"]["opt"]["n"] = 5
            result["own"][0].append(2)
            made.get("base", "hosts").append("z")
        self.assertEqual((base, child), kept)
        child["own"][0].append(3)
        base["db"]["opt"]["n"] = 7
        self.assertEqual(made.all("child"), wanted)

    def test_profiles_defined_anew(self):
        made = config(low={"x": 1, "y": "${x}"}, mid=({}, ["low"]), top=({"z": 3}, ["mid"]))
        self.assertEqual(made.all("top"), {"x": 1, "y": 1, "z": 3})
        made.define("low", {"x": 2, "y": "${x}"})
        self.assertEqual(made.all("top"), {"x": 2, "y": 2, "z": 3})
        made.define("mid", {"w": 0})
        self.assertEqual(made.all("top"), {"w": 0, "z": 3})
        made.define("mid", {}, ["later"])
        self.fault(made, "top", "z")
        made.define("later", {"v": 1})
        self.assertEqual(made.all("top"), {"v": 1, "z": 3})

    def test_a_common_parent_is_applied_once(self):
        made = config(
            base={"color": "grey", "size": 1, "tags": ["base"]},
            one=({"color": "red", "tags": ["one"]}, ["base"]),
            two=({"size": 2, "tags+": ["two"]}, ["base"]),
            both=({"tags+": ["both"]}, ["one", "two", "base"]),
        )
        self.assertEqual(
            made.all("both"), {"color": "red", "size": 2, "tags": ["one", "two", "both"]}
        )
        self.assertEqual(made.get("two", "tags"), ["base", "two"])

    def test_marks_and_none_at_every_depth(self):
        made = config(
            low={"new": {"a+": [1, 1, 2], "b": None, "deep": {"c+": [3], "d": None}}, "text": "t",
                 "gone": {"x": 1}, "list": [1]},
            top=({"text": {"e+": [4], "f": None}, "gone": None, "list": None}, ["low"]),
            last=({"gone": {"y": 2}, "list+": [2]}, ["top"]),
        )
        self.assertEqual(made.all("last"), {
            "new": {"a": [1, 2], "deep": {"c": [3]}}, "text": {"e": [4]}, "gone": {"y": 2},
            "list": [2],
        })

    def test_plain_then_minus_then_plus(self):
        made = config(
            low={"hosts": ["old"]},
            top=({"hosts+": ["a", "d"], "hosts-": ["a", "b"], "hosts": ["a", "b", "c", "b"]},
                 ["low"]),
        )
        self.assertEqual(made.all("top"), {"hosts": ["c", "a", "d"]})

    def test_minus(self):
        made = config(
            low={"n": {"hosts": ["a", "${b}", "c", "a"]}, "b": "c", "word": "a"},
            top=({"n": {"hosts-": ["a", "c", "x"], "none-": ["a"]}}, ["low"]),
            bad=({"word-": ["a"]}, ["low"]),
            worse=({"n": {"hosts-": "a"}}, ["low"]),
            bad_plus=({"word+": ["a"]}, ["low"]),
        )
        self.assertEqual(made.all("top"), {"n": {"hosts": ["c"]}, "b": "c", "word": "a"})
        self.assertEqual(made.get("low", "n.hosts"), ["a", "c", "c", "a"])
        for name in ("bad", "worse", "bad_plus"):
            self.fault(made, name, "b")

    def test_values_in_texts(self):
        made = config(low={
            "on": True, "off": False, "n": 1.5, "list": [1, "${on}"], "one": "${list}",
            "text": "${on}/${off}/${n}", "bad": "all: ${list}", "nest": [{"x": ["<${n}>"]}],
            "flag": "${off}",
        })
        self.assertEqual(made.get("low", "text"), "true/false/1.5")
        self.assertIs(made.get("low", "flag"), False)
        self.assertEqual(made.get("low", "one"), [1, True])
        self.assertEqual(made.get("low", "nest"), [{"x": ["<1.5>"]}])
        self.fault(made, "low", "bad")

    def test_what_comes_out_is_not_searched_again(self):
        made = config(low={
            "name": "shop", "plain": "$${name}", "whole": "${plain}", "in": "<${plain}|${name}>",
            "twice": "${in}${whole}", "none": "$${none}-${plain}",
        })
        self.assertEqual(made.all("low"), {
            "name": "shop", "plain": "${name}", "whole": "${name}", "in": "<${name}|shop>",
            "twice": "<${name}|shop>${name}", "none": "${none}-${name}",
        })

    def test_paths_through_references(self):
        made = config(
            low={"db": "${sites.main}", "sites": {"main": "${sites.b}", "b": {"host": "h${n}"}},
                 "n": 1, "url": "http://${db.host}/", "word": "x${n}"},
            top=({"n": 2, "bad": "${word.host}"}, ["low"]),
        )
        self.assertEqual(made.get("top", "db.host"), "h2")
        self.assertEqual(made.get("top", "url"), "http://h2/")
        self.assertEqual(made.get("low", "url"), "http://h1/")
        self.fault(made, "top", "bad")
        self.fault(made, "top", "db.port")

    def test_settings_that_need_themselves(self):
        made = config(
            good={"a": {"b": 1, "c": "${a.b}", "d": "<${a.c}>"}},
            bad={"a": {"b": 1, "c": "${a}"}, "p": "${q}", "q": "${p}", "r": "${p.x}",
                 "s": "${s.t}", "u": "-${u}"},
        )
        self.assertEqual(made.all("good"), {"a": {"b": 1, "c": 1, "d": "<1>"}})
        self.assertEqual(made.get("bad", "a.b"), 1)
        for path in ("a", "a.c", "p", "r", "s", "u"):
            self.fault(made, "bad", path)
        with self.assertRaises(ConfigError):
            made.all("bad")

    def test_diff(self):
        made = config(
            low={"a": {"z": 1, "y": {"k": 1}, "same": [1]}, "a-b": 1, "list": [1, 2], "e": {},
                 "n": "${a.z}", "d": {"p": 1}},
            top=({"a": {"z": 2, "y": 5, "new": {"q": None}}, "a-b": 2, "list-": [1], "e": None,
                  "d": {"p": 1}}, ["low"]),
        )
        self.assertEqual(made.diff("low", "top"), [
            ("a-b", 1, 2),
            ("a.new", layers.MISSING, {}),
            ("a.y", {"k": 1}, 5),
            ("a.z", 1, 2),
            ("e", {}, layers.MISSING),
            ("list", [1, 2], [2]),
            ("n", 1, 2),
        ])
        self.assertEqual(made.diff("top", "low")[1], ("a.new", {}, layers.MISSING))
        self.assertEqual(made.diff("low", "low"), [])
        with self.assertRaises(ConfigError):
            made.diff("low", "none")


if __name__ == "__main__":
    unittest.main()
