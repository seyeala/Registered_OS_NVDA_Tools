import unittest

from layers import Config, ConfigError


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.config = Config()
        self.config.define("base", {
            "name": "shop",
            "db": {"host": "localhost", "port": 5432},
            "url": "db://${db.host}:${db.port}/${name}",
            "hosts": ["a"],
        })
        self.config.define(
            "live", {"db": {"host": "db1"}, "hosts+": ["a", "b"], "copy": "${db}"}, ["base"]
        )

    def test_values_of_a_profile(self):
        self.assertEqual(self.config.get("base", "db.port"), 5432)
        self.assertEqual(self.config.get("base", "url"), "db://localhost:5432/shop")

    def test_a_profile_builds_on_another(self):
        self.assertEqual(self.config.all("live"), {
            "name": "shop",
            "db": {"host": "db1", "port": 5432},
            "url": "db://db1:5432/shop",
            "hosts": ["a", "b"],
            "copy": {"host": "db1", "port": 5432},
        })

    def test_none_removes(self):
        self.config.define("small", {"db": {"port": None}, "url": None}, ["base"])
        self.assertEqual(self.config.get("small", "db"), {"host": "localhost"})
        with self.assertRaises(ConfigError):
            self.config.get("small", "url")

    def test_a_plain_dollar(self):
        self.config.define("text", {"help": "write $${name} for ${name}"}, ["base"])
        self.assertEqual(self.config.get("text", "help"), "write ${name} for shop")

    def test_faults(self):
        self.config.define("a", {"x": "${y}", "y": "${x}", "z": "${none}"}, [])
        self.config.define("b", {}, ["c"])
        self.config.define("c", {}, ["b"])
        for name, path in (("a", "x"), ("a", "z"), ("b", "x"), ("none", "x"), ("a", "w")):
            with self.assertRaises(ConfigError):
                self.config.get(name, path)


if __name__ == "__main__":
    unittest.main()
