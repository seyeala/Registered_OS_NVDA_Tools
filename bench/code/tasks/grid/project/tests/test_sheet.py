import unittest

from grid import Error, Sheet


def sheet(**cells):
    made = Sheet()
    for cell, content in cells.items():
        made.set(cell, content)
    return made


class SheetTest(unittest.TestCase):
    def test_contents(self):
        made = sheet(A1=5, B1="five", C1="=A1")
        self.assertEqual([made.value(cell) for cell in ("A1", "b1", "C1", "D1")], [5, "five", 5, None])
        self.assertEqual(made.content("C1"), "=A1")
        made.set("B1", None)
        self.assertIsNone(made.content("B1"))
        with self.assertRaises(ValueError):
            made.set("1A", 5)

    def test_arithmetic(self):
        made = sheet(A1=6, A2='=2 + a1 * 3', A3="=(2+A1)*-3", A4='="n: " & $A$1 & "."')
        self.assertEqual([made.value(cell) for cell in ("A2", "A3", "A4")], [20, -24, "n: 6."])

    def test_functions(self):
        made = sheet(A1=1, B1="x", A2=3, B3=5)
        for formula, value in (
            ("=SUM(A1:B3)", 9), ("=count(A1:B3, 7)", 4), ("=MIN(A1:B3)", 1), ("=MAX(A1:B2)*2", 6),
        ):
            made.set("D1", formula)
            self.assertEqual(made.value("D1"), value)

    def test_a_change_is_seen(self):
        made = sheet(A1=1, B1="=A1+1", B2="=SUM(A1:A3)")
        self.assertEqual((made.value("B1"), made.value("B2")), (2, 1))
        made.set("A1", 5)
        made.set("A3", 1)
        self.assertEqual((made.value("B1"), made.value("B2")), (6, 6))

    def test_errors(self):
        made = sheet(
            A1="x", B1="=A1+1", B2="=1/0", B3="=1+", B4="=B4", B5="=AVG(A1)", B6="=B2+1", B7="=A1:A2"
        )
        self.assertEqual(
            [made.value(f"B{row}") for row in range(1, 8)],
            [Error("#VALUE!"), Error("#DIV/0!"), Error("#SYNTAX!"), Error("#CYCLE!"),
             Error("#SYNTAX!"), Error("#DIV/0!"), Error("#SYNTAX!")],
        )


if __name__ == "__main__":
    unittest.main()
