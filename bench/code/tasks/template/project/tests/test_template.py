import unittest

from plait import Template, TemplateError


def render(source, **data):
    return Template(source).render(data)


class TemplateTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(render("Dear {user.name}, {{ok}", user={"name": "Ann"}), "Dear Ann, {ok}")
        self.assertEqual(render("[{a.1}{a.2}{b.c}]", a=[1, 2]), "[2]")

    def test_filters(self):
        self.assertEqual(render("{a | trim | upper | cut 2}", a=" abc "), "AB")
        self.assertEqual(render('{a | join "-"} {b | default "none"}', a=[1, True]), "1-yes none")

    def test_escape(self):
        self.assertEqual(render("<b>{a}</b>{a | raw}", a="x<y"), "<b>x&lt;y</b>x<y")

    def test_lines(self):
        source = "List:\n{#each x in items}\n- {loop.number} {x}\n{#none}\nempty\n{/each}\nEnd\n"
        self.assertEqual(render(source, items=["a", "b"]), "List:\n- 1 a\n- 2 b\nEnd\n")
        self.assertEqual(render(source), "List:\nempty\nEnd\n")

    def test_conditions(self):
        source = "{#if a}yes{#else}no{/if}{#if not a}!{/if}"
        self.assertEqual([render(source, a=a) for a in ("x", "", [])], ["yes", "no!", "no!"])

    def test_errors(self):
        for source in ("{a", "{#if a}", "{/if}", "{a | shout}", "{#each x of y}{/each}", "{a | cut}"):
            with self.assertRaises(TemplateError, msg=source):
                Template(source)


if __name__ == "__main__":
    unittest.main()
