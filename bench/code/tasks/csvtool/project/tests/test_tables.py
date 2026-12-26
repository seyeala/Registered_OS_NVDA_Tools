import datetime
import unittest
from decimal import Decimal

from tables import Table, TableError, dump, parse, typed

TEXT = """\
item,price,sold,on
pen,1.50,3,2024-01-31
"ink, blue",12.25,,2024-02-01
pen,1.70,5,2024-02-01
"""


class TablesTest(unittest.TestCase):
    def test_there_and_back(self):
        table = parse(TEXT)
        self.assertEqual(table.rows[1], ("ink, blue", "12.25", None, "2024-02-01"))
        self.assertEqual(dump(table), TEXT)
        self.assertEqual(dump(typed(table)), TEXT)
        self.assertEqual(parse('a;b\r\n"x ""y""";2\r\n', ";").rows, [('x "y"', "2")])

    def test_kinds(self):
        table = typed(parse(TEXT))
        self.assertEqual(table.column("price")[0], Decimal("1.50"))
        self.assertEqual(table.column("sold"), [3, None, 5])
        self.assertEqual(table.column("on")[0], datetime.date(2024, 1, 31))

    def test_faults(self):
        for text, line in (("", 1), ("a,b\n1\n", 2), ('a\n"x\n', 2), ('a\n"x"y\n', 2), ("a,\n", 1)):
            with self.assertRaises(TableError) as caught:
                parse(text)
            self.assertEqual(caught.exception.line, line)
        with self.assertRaises(TableError):
            Table(["a", "a"])

    def test_sorting(self):
        table = Table(["a"], [(2,), (None,), (3,), (1,)])
        self.assertEqual(table.sorted_by("a").column("a"), [1, 2, 3, None])

    def test_groups(self):
        table = typed(parse(TEXT)).group(["item"], [("sum", "sold"), ("mean", "price")])
        self.assertEqual(table.names, ["item", "sum(sold)", "mean(price)"])
        self.assertEqual(
            table.rows, [("pen", 8, Decimal("1.6")), ("ink, blue", None, Decimal("12.25"))]
        )


if __name__ == "__main__":
    unittest.main()
