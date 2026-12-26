import copy
import unittest

from plait import Template, TemplateError


def render(source, **data):
    return Template(source).render(data)


class HiddenTest(unittest.TestCase):
    def test_escape_comes_after_the_filters(self):
        self.assertEqual(render("{a | cut 3}|{a | upper}", a="r&d <x>"), "r&amp;d|R&amp;D &lt;X&gt;")
        self.assertEqual(render("{a | raw | upper}{a | lower | raw}", a="R&d"), "R&Dr&d")

    def test_all_text_of_values_is_escaped(self):
        self.assertEqual(render("{a}", a=["<", 1, 'q"']), "&lt;, 1, q&quot;")
        self.assertEqual(render('{a | join "&"} & {b | default "<none>"}', a=["x", ">"]), "x&amp;&gt; & &lt;none&gt;")
        self.assertEqual(render('{a | join "<br>" | raw}', a=["x", "y"]), "x<br>y")

    def test_missing_values_stay_missing(self):
        for chain in ("upper", "lower", "trim", "cut 3", 'join ", "', "raw", "trim | upper"):
            for data in ({}, {"a": None}):
                self.assertEqual(render(f'{{a | {chain} | default "none"}}', **data), "none", chain)
                self.assertEqual(render(f"[{{a | {chain}}}]", **data), "[]", chain)
        self.assertEqual(render('{a | default "none" | upper}', a=""), "")
        self.assertEqual(render('{a | default "none"} {b | trim | default "none"}', a=0, b=" "), "0 ")

    def test_what_is_true(self):
        source = "{#if a}yes{#else}no{/if}"
        for value in (0, 0.0, " ", [0], {"b": None}, True):
            self.assertEqual(render(source, a=value), "yes", repr(value))
        for value in (None, False, "", [], {}):
            self.assertEqual(render(source, a=value), "no", repr(value))
        self.assertEqual(render("{#if not a}free{/if}{#if not b}?{/if}", a=0), "?")

    def test_names_after_a_loop(self):
        data = {"x": "out", "loop": "mine", "xs": [1, 2], "ys": ["a"]}
        before = copy.deepcopy(data)
        template = Template("{x}{loop}{#each x in xs}{x}{/each}{x}{loop}{#each x in no}{#none}{x}{/each}")
        for _ in range(2):
            self.assertEqual(template.render(data), "outmine12outmineout")
        self.assertEqual(data, before)
        self.assertEqual(render("{#each x in xs}{x}{/each}[{x}{loop.number}]", xs=[1, 2]), "12[]")

    def test_loops_in_loops(self):
        source = "{#each x in xs}{#each x in x}{x}{loop.number}{/each}{loop.number}{x.0}{#if loop.last}.{#else};{/if}{/each}"
        self.assertEqual(render(source, xs=[["a", "b"], ["c"]]), "a1b21a;c12c.")
        source = "{#each x in xs}{#each y in x.ys}{y}{#none}{loop.number}{x.n}{/each}{/each}{y}"
        self.assertEqual(render(source, xs=[{"n": "p"}, {"ys": [7]}, {"n": "q"}]), "1p73q")

    def test_quotes_protect_an_argument(self):
        self.assertEqual(render('{a | join " | " | upper}!', a=["x", "y"]), "X | Y!")
        self.assertEqual(render('{a | join "}{"}!', a=["x", "y"]), "x}{y!")
        self.assertEqual(render('{b | default "|}" | join "|"}{a}', a=1), "|}1")
        for source in ('{a | default "x}', "{a | }", "{a || upper}", '{a | shout "|"}'):
            with self.assertRaises(TemplateError, msg=source):
                Template(source)

    def test_a_tag_on_the_last_line(self):
        self.assertEqual(render("{#if a}\n  x\n  {/if}", a=1), "  x\n")
        self.assertEqual(render("{#if a}\n  x\n{/if} \t", a=1), "  x\n")
        self.assertEqual(render(" {#if a}\n\t{#if a} \nx\n\n {/if}\n {/if} !\n", a=1), "x\n\n  !\n")
        self.assertEqual(render("  {a}  \n  {a}", a=1), "  1  \n  1")

    def test_between(self):
        source = "{#each x in xs}{x}{#between}, {/each}"
        self.assertEqual([render(source, xs=list("abc")[:n]) for n in range(4)], ["", "a", "a, b", "a, b, c"])
        source = "{#each x in xs}{#between}{x}{loop.number}{#if loop.last}!{/if}{x | upper};{/each}{x}"
        self.assertEqual(render(source, xs=list("abc")), "a1A;b2B;")

    def test_between_and_none(self):
        parts = "{#between}, ", "{#none}nobody"
        for first, second in (parts, parts[::-1]):
            source = "{#each x in xs}{x}" + first + second + "{/each}."
            self.assertEqual(render(source, xs=[1, 2]), "1, 2.")
            self.assertEqual(render(source, xs=[1]), "1.")
            self.assertEqual(render(source), "nobody.")

    def test_between_with_loops_inside(self):
        source = "{#each x in xs}{#each y in x}{y}{#between}+{/each}{#between}{#each y in x}{#between}-{/each}/{/each}"
        self.assertEqual(render(source, xs=[[1, 2, 3], [4], [5, 6]]), "1+2+3--/4/5+6")

    def test_between_on_its_own_line(self):
        source = "{#each x in xs}\n* {x}\n  {#between}\n--\n{#none}\nnothing\n{/each}"
        self.assertEqual(render(source, xs=[1, 2]), "* 1\n--\n* 2\n")
        self.assertEqual(render(source), "nothing\n")

    def test_between_out_of_place(self):
        for source in (
            "{#between}",
            "{#if a}{#between}{/if}",
            "{#each x in xs}{#if x}{#between}{/if}{/each}",
            "{#each x in xs}{#between}{#between}{/each}",
            "{#each x in xs}{#between}{#none}{#between}{/each}",
            "{#each x in xs}{#none}{#between}{#none}{/each}",
            "{#each x in xs}{#between}",
        ):
            with self.assertRaises(TemplateError, msg=source):
                Template(source)


if __name__ == "__main__":
    unittest.main()
