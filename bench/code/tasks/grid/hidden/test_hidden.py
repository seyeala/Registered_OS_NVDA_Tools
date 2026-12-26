import unittest

from grid import Error, Sheet


def sheet(**cells):
    made = Sheet()
    for cell, content in cells.items():
        made.set(cell, content)
    return made


def result(formula, **cells):
    made = sheet(**cells)
    made.set("Z99", formula)
    return made.value("Z99")


class HiddenTest(unittest.TestCase):
    def test_changes_reach_all_cells(self):
        made = sheet(A1=1, B1="=A1+1", C1="=SUM(B1:B2)", D1="=C1*2", E1="=D1&C1")
        self.assertEqual((made.value("D1"), made.value("E1")), (4, "42"))
        made.set("A1", 4)
        self.assertEqual((made.value("D1"), made.value("E1")), (10, "105"))
        made.set("B2", "=A1/0")
        self.assertEqual(made.value("E1"), Error("#DIV/0!"))
        made.set("B2", "")
        made.set("B1", None)
        self.assertEqual((made.value("D1"), made.value("E1")), (0, "00"))

    def test_operators_go_from_left_to_right(self):
        for formula, value in (
            ("=10-3-2", 5), ("=100/10/5*2", 4), ("=1-2*3-4+5", -4), ("=-2-3", -5), ("=2*-3-1", -7),
            ("=10-(3-2)", 9), ("=1&2-1-1&3", "103"), ("=8/4*2", 4),
        ):
            self.assertEqual(result(formula), value, formula)

    def test_texts_with_numbers(self):
        self.assertEqual(result('="page " & 4/2'), "page 2")
        self.assertEqual(result('=1/4 & "|" & A1 & "|" & B1 & "|" & 0-6/3', B1=3.0), "0.25||3|-2")

    def test_ranges_between_any_corners(self):
        cells = {"A1": 1, "B1": 2, "A2": 4, "B2": 8, "C3": 16}
        for corners in ("A1:B2", "B2:A1", "A2:B1", "$B1:a$2"):
            self.assertEqual(result(f"=SUM({corners})", **cells), 15, corners)

    def test_errors_in_functions(self):
        cells = {"A1": 1, "A2": "=1/0", "B1": "=C9+1", "B2": "=)", "C9": "text"}
        for name in ("SUM", "COUNT", "MIN", "MAX"):
            self.assertEqual(result(f"={name}(A1:A3)", **cells), Error("#DIV/0!"))
            # Row by row: B1 comes before A2.
            self.assertEqual(result(f"={name}(3, B2:A1, A2)", **cells), Error("#VALUE!"))
            self.assertEqual(result(f"={name}(A3:A5, B2, A2)", **cells), Error("#SYNTAX!"))
            self.assertEqual(result(f"={name}(A1, C9)", **cells), Error("#VALUE!"))

    def test_circles(self):
        made = sheet(
            A1="=1/0+B1", B1="=C1", C1="=A1", D1="=C1+1", E1="=SUM(E1:E3)", F1="=1/0+D1", G1="=B1 +"
        )
        for order in ("ABCDEFG", "GFEDCBA", "DCABFEG"):
            again = sheet(**{f"{column}1": made.content(f"{column}1") for column in order})
            values = {column: again.value(f"{column}1").code for column in order}
            self.assertEqual(values, {
                "A": "#CYCLE!", "B": "#CYCLE!", "C": "#CYCLE!", "D": "#CYCLE!", "E": "#CYCLE!",
                "F": "#DIV/0!", "G": "#SYNTAX!",
            })
            again.set("C1", 7)
            self.assertEqual(again.value("A1"), Error("#DIV/0!"))
            self.assertEqual((again.value("B1"), again.value("D1")), (7, 8))

    def test_insert_rows(self):
        made = sheet(
            A1=1, A2=2, A3=3, B1="=A1+A2", B3="=A3*10", C1="=SUM(A1:A3)", C2="=SUM(A2:A3)",
            C3="=SUM(A1:A1)", D1="=B9",
        )
        self.assertEqual(made.value("C1"), 6)
        made.insert_rows(2, 2)
        self.assertEqual(
            {cell: made.content(cell) for cell in ("A1", "A2", "A4", "A5", "B1", "B3", "B5", "D1")},
            {"A1": 1, "A2": None, "A4": 2, "A5": 3, "B1": "=A1+A4", "B3": None, "B5": "=A5*10",
             "D1": "=B11"},
        )
        self.assertEqual(
            [made.content(cell) for cell in ("C1", "C4", "C5")],
            ["=SUM(A1:A5)", "=SUM(A4:A5)", "=SUM(A1:A1)"],
        )
        made.set("A3", 100)
        self.assertEqual([made.value(cell) for cell in ("B1", "C1", "C4", "B5")], [3, 106, 5, 30])

    def test_only_rows_of_references_change(self):
        formula = '= b9 +$c$10 & "A9 to B10" & sum( 9, $A9:b$12,Aa10 )-9.10'
        made = sheet(A1=formula, A2="A9", A3="=A9+", A4="=A9 B9", A5="text = A9")
        made.insert_rows(9)
        self.assertEqual(
            made.content("A1"), '= b10 +$c$11 & "A9 to B10" & sum( 9, $A10:b$13,Aa11 )-9.10'
        )
        self.assertEqual(
            [made.content(f"A{row}") for row in range(2, 6)], ["A9", "=A9+", "=A9 B9", "text = A9"]
        )
        made.delete_rows(10)
        self.assertEqual(
            made.content("A1"), '= #REF! +$c$10 & "A9 to B10" & sum( 9, $A10:b$12,Aa10 )-9.10'
        )
        self.assertEqual(made.content("A3"), "=A9+")

    def test_delete_rows(self):
        made = sheet(
            A1=1, A2=2, A3=3, A4=4, A5=5, B1="=A1+A2", B4="=A5-A1", B5="=2*(A3+1)", C1="=A4",
        )
        self.assertEqual(made.value("B1"), 3)
        made.delete_rows(2, 2)
        self.assertEqual([made.content(f"A{row}") for row in range(1, 5)], [1, 4, 5, None])
        self.assertEqual(
            [made.content(cell) for cell in ("B1", "B2", "B3", "C1")],
            ["=A1+#REF!", "=A3-A1", "=2*(#REF!+1)", "=A2"],
        )
        self.assertEqual(
            [made.value(cell) for cell in ("B1", "B2", "B3", "C1")],
            [Error("#REF!"), 4, Error("#REF!"), 4],
        )

    def test_ranges_lose_rows(self):
        for before, after in (
            ("A1:B2", "A1:B2"), ("A1:B3", "A1:B2"), ("A1:B4", "A1:B2"), ("A1:B5", "A1:B3"),
            ("A3:B5", "A3:B3"), ("A4:B6", "A3:B4"), ("A5:B6", "A3:B4"), ("B6:A4", "B4:A3"),
            ("B4:A2", "B2:A2"), ("B$5:$A1", "B$3:$A1"), ("A3:B4", None), ("A4:B3", None),
            ("A4:C4", None),
        ):
            made = sheet(D1=f"=COUNT({before}, 1)")
            made.delete_rows(3, 2)
            wanted = f"=COUNT({after or '#REF!'}, 1)"
            self.assertEqual(made.content("D1"), wanted, before)
            self.assertEqual(made.value("D1"), 1 if after else Error("#REF!"))

    def test_values_after_moving_there_and_back(self):
        made = sheet(A1=1, A2=2, A3="=A1+A2", A4="=SUM(A3:A1)", B1="=MAX(A4,A9)", B9="=B1")
        contents = {cell: made.content(cell) for cell in ("A1", "A2", "A3", "A4", "B1", "B9")}
        made.insert_rows(1, 3)
        self.assertEqual([made.value(cell) for cell in ("A6", "A7", "B4", "B12")], [3, 6, 6, 6])
        self.assertEqual(made.content("A7"), "=SUM(A6:A4)")
        made.delete_rows(1, 3)
        self.assertEqual({cell: made.content(cell) for cell in contents}, contents)
        self.assertEqual(made.value("B9"), 6)

    def test_lost_references_and_mistakes(self):
        self.assertEqual(result("=1+#REF!*2"), Error("#REF!"))
        self.assertEqual(result("=1/0-#REF!"), Error("#DIV/0!"))
        self.assertEqual(result("=COUNT(#REF!, 1/0)"), Error("#REF!"))
        self.assertEqual(result("=1 #REF!"), Error("#SYNTAX!"))
        made = sheet(A1="=B2", B2=1)
        for row, count in ((0, 1), (1, 0), (-1, 1), (2, -1)):
            for change in (made.insert_rows, made.delete_rows):
                with self.assertRaises(ValueError):
                    change(row, count)
        self.assertEqual((made.content("A1"), made.value("A1")), ("=B2", 1))


if __name__ == "__main__":
    unittest.main()
