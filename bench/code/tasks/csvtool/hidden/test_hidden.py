import datetime
import unittest
from decimal import Decimal

from tables import Table, TableError, dump, parse, typed


class HiddenTest(unittest.TestCase):
    def test_missing_is_not_empty(self):
        table = parse('a,b\n"",\n,""\n"",""')
        self.assertEqual(table.rows, [("", None), (None, ""), ("", "")])
        self.assertEqual(dump(table), 'a,b\n"",\n,""\n"",""\n')
        self.assertEqual(typed(table), table)

    def test_blank_lines(self):
        self.assertEqual(parse("\n\r\na,b\n\n1,2\n\r\n\n3,4\n\n").rows, [("1", "2"), ("3", "4")])
        self.assertEqual(parse('\na\n\n1\n""\r\n\r\n').rows, [(None,), ("1",), ("",), (None,)])
        table = Table(["only"], [(None,), ("x",), (None,), (None,)])
        self.assertEqual(dump(table), "only\n\nx\n\n\n")
        self.assertEqual(parse(dump(table)), table)
        self.assertEqual(typed(Table(["n"], [(None,), ("4",)])).rows, [(None,), (4,)])

    def test_all_texts_survive(self):
        texts = ["", " x ", 'say "hi"', '"', "a\rb", "end\r", "\r\n", "two\nlines\n", "a;b", "a,b", "'"]
        rows = [(text, None if n % 3 else "z", texts[-n]) for n, text in enumerate(texts)]
        table = Table(["x;y", "q\r", 'the "z"'], rows)
        for delimiter in ",;\t":
            self.assertEqual(parse(dump(table, delimiter), delimiter), table)
        self.assertEqual(dump(Table(["a", "b"], [("x;y", " '")])), "a,b\nx;y, '\n")
        self.assertEqual(parse('a,b\nx"y"z, "1"\n').rows, [('x"y"z', ' "1"')])

    def test_lines_of_faults(self):
        for text, line in (
            ('a,b\n"1\n2\n3",4\n5\n', 5),
            ('a,b\r\n\r\n"1\r\n2",3\r\n\r\n"4"x,5\r\n', 6),
            ('a,b\n\n1,"x\ny\n', 3),
            ('"a\nb",c\n1,"2\n",3\n', 3),
            ("\n\na,,b\n", 3),
        ):
            with self.assertRaises(TableError) as caught:
                parse(text)
            self.assertEqual(caught.exception.line, line, text)

    def test_what_is_a_number(self):
        for texts, values in (
            (["0", "-12", None], [0, -12, None]),
            (["1", "-0.50", None], [Decimal(1), Decimal("-0.5"), None]),
            (["007", "8"], None),
            (["1", "00.5"], None),
            (["1_000"], None),
            ([" 7"], None),
            (["7\n"], None),
            (["+7"], None),
            (["1e3"], None),
            (["NaN"], None),
            (["Infinity", "1"], None),
            ([".5"], None),
            (["5."], None),
            (["\u0663"], None),
            (["1", ""], None),
        ):
            with self.subTest(texts=texts):
                table = typed(Table(["t"], [(text,) for text in texts]))
                self.assertEqual(table.column("t"), values or texts)
                self.assertEqual(
                    [type(v) for v in table.column("t")], [type(v) for v in values or texts]
                )

    def test_what_is_a_date(self):
        table = typed(parse("a,b,c,d\n2024-02-29,2023-02-29,2024-W01-1,2024-01-01\n,2023-02-28,,5\n"))
        self.assertEqual(table.rows[0], (
            datetime.date(2024, 2, 29), "2023-02-29", "2024-W01-1", "2024-01-01",
        ))
        self.assertEqual(table.rows[1], (None, "2023-02-28", None, "5"))

    def test_numbers_are_written_plainly(self):
        text = "a,b\n0.0000001,1.50\n12.000,-3.0\n"
        self.assertEqual(dump(typed(parse(text))), text)
        self.assertEqual(dump(Table(["n"], [(Decimal("2E+3"),)])), "n\n2000\n")

    def test_sorting_backwards(self):
        rows = [(1, "a"), (None, "b"), (2, "c"), (1, "d"), (None, "e"), (2, "f")]
        table = Table(["n", "t"], rows)
        self.assertEqual("".join(table.sorted_by("n", reverse=True).column("t")), "cfadbe")
        self.assertEqual("".join(table.sorted_by("n").column("t")), "adcfbe")
        self.assertEqual(table.rows, rows)

    def test_means(self):
        table = Table(["g", "n"], [("a", 1), ("a", None), ("a", 2), (None, 5), ("b", None), (None, 6)])
        self.assertEqual(
            table.group(["g"], [("mean", "n"), ("count", "n")]).rows,
            [("a", Decimal("1.5"), 2), (None, Decimal("5.5"), 2), ("b", None, 0)],
        )
        for values, mean in (
            (["0.0001", "0.0002", "0.0000"], "0.0001"),
            (["0.0000", "0.0001"], "0.0001"),
            (["0.0002", "0.0003"], "0.0003"),
            (["0.0000", "-0.0001"], "-0.0001"),
            (["1", "0", "0"], "0.3333"),
        ):
            table = Table(["n"], [(Decimal(value),) for value in values])
            self.assertEqual(table.group([], [("mean", "n")]).rows, [(Decimal(mean),)])

    def test_pivot(self):
        table = Table(
            ["who", "month", "paid"],
            [("Bo", 10, 5), ("Al", 9, 2), ("Bo", 10, 7), (None, 9, None), ("Al", None, 1), (None, 9, 4)],
        )
        self.assertEqual(
            table.pivot("who", "month", "paid", "sum"),
            Table(["who", "9", "10", "(missing)"], [("Bo", None, 12, None), ("Al", 2, None, 1),
                                                    (None, 4, None, None)]),
        )
        self.assertEqual(
            table.pivot("who", "month", "paid", "count").rows,
            [("Bo", 0, 2, 0), ("Al", 1, 0, 1), (None, 1, 0, 0)],
        )
        self.assertEqual(table.pivot("month", "who", "paid", "mean").names, ["month", "Al", "Bo", "(missing)"])

    def test_names_in_a_pivot(self):
        day = datetime.date(2024, 3, 1)
        table = Table(["d", "p", "t"], [(day, Decimal("0.0000001"), 'a,"b"'), (day, Decimal(3), "t")])
        self.assertEqual(table.pivot("t", "d", "p", "max").names, ["t", "2024-03-01"])
        self.assertEqual(table.pivot("t", "p", "p", "count").names, ["t", "0.0000001", "3"])
        self.assertEqual(table.pivot("d", "t", "p", "min"), Table(["d", 'a,"b"', "t"], [
            (day, Decimal("0.0000001"), Decimal(3)),
        ]))
        with self.assertRaises(TableError):
            table.pivot("t", "t", "p", "count")
        clash = Table(["a", "b"], [(1, None), (1, "(missing)")])
        with self.assertRaises(TableError):
            clash.pivot("a", "b", "a", "count")

    def test_pivots_that_do_not_work(self):
        table = Table(["a", "b", "c"], [(1, 2, "x")])
        for question in (("z", "b", "c", "count"), ("a", "z", "c", "count"), ("a", "b", "z", "count"),
                         ("a", "b", "c", "sum"), ("a", "b", "c", "median")):
            with self.assertRaises(TableError):
                table.pivot(*question)
        self.assertEqual(Table(["a", "b"]).pivot("a", "b", "b", "sum"), Table(["a"]))


if __name__ == "__main__":
    unittest.main()
