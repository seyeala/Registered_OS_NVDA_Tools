import unittest

from textdoc import Document, markup


class DocumentTest(unittest.TestCase):
    def test_edit(self):
        document = Document("a cat")
        document.insert(2, "black ")
        document.delete(0, 2)
        self.assertEqual(document.text, "black cat")

    def test_styles_move_with_the_text(self):
        document = Document("one two three")
        document.style(4, 7, "bold")
        document.insert(5, "xx")
        self.assertEqual(document.spans(), [(4, 9, "bold")])
        document.delete(0, 6)
        self.assertEqual(document.spans(), [(0, 3, "bold")])

    def test_unstyle_in_the_middle(self):
        document = Document("one two three")
        document.style(0, 13, "bold")
        document.unstyle(4, 7, "bold")
        self.assertEqual(document.spans(), [(0, 4, "bold"), (7, 13, "bold")])

    def test_undo_and_redo(self):
        document = Document("one")
        document.insert(3, " two")
        document.insert(7, " three")
        self.assertTrue(document.undo())
        self.assertEqual(document.text, "one two")
        self.assertTrue(document.redo())
        self.assertFalse(document.redo())
        self.assertEqual(document.text, "one two three")

    def test_typing_is_one_step(self):
        document = Document()
        for pos, letter in enumerate("word"):
            document.insert(pos, letter)
        document.undo()
        self.assertEqual(document.text, "")

    def test_group(self):
        document = Document("one")
        with document.group():
            document.delete(0, 3)
            document.insert(0, "two")
        document.undo()
        self.assertEqual(document.text, "one")

    def test_markup(self):
        document = Document("one two three")
        document.style(0, 7, "bold")
        document.style(4, 13, "italic")
        self.assertEqual(
            markup(document), "[bold]one [italic]two[/italic][/bold][italic] three[/italic]"
        )

    def test_mistakes(self):
        document = Document("one")
        for start, end in ((-1, 2), (2, 1), (0, 4)):
            with self.assertRaises(ValueError):
                document.delete(start, end)


if __name__ == "__main__":
    unittest.main()
