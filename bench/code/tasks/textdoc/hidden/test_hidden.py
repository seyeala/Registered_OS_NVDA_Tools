import unittest

from textdoc import Document, markup


def typed(document, pos, text):
    for letter in text:
        document.insert(pos, letter)
        pos += 1


def look(document):
    return document.text, document.spans()


class HiddenTest(unittest.TestCase):
    def test_text_put_in_has_the_styles_of_the_character_before(self):
        document = Document("one two")
        document.style(0, 3, "bold")
        document.style(3, 7, "italic")
        document.insert(3, "!")
        self.assertEqual(document.spans(), [(0, 4, "bold"), (4, 8, "italic")])
        document.insert(0, "> ")
        self.assertEqual(document.spans(), [(2, 6, "bold"), (6, 10, "italic")])

    def test_spans_are_as_long_as_possible(self):
        document = Document("one two three")
        document.style(3, 7, "bold")
        document.style(0, 3, "bold")
        self.assertEqual(document.spans(), [(0, 7, "bold")])
        document.unstyle(4, 7, "bold")
        document.style(7, 13, "bold")
        document.delete(4, 7)
        self.assertEqual(document.spans(), [(0, 10, "bold")])
        self.assertEqual(markup(document), "[bold]one  three[/bold]")
        document.insert(5, "x")
        self.assertEqual(document.spans(), [(0, 11, "bold")])

    def test_undo_restores_styles_exactly(self):
        document = Document("one two three")
        states = [look(document)]
        for edit in (
            lambda: document.style(4, 7, "bold"),
            lambda: document.insert(0, "zero "),
            lambda: document.delete(6, 10),
            lambda: document.insert(7, "wo"),
            lambda: document.unstyle(7, 8, "bold"),
            lambda: document.delete(0, len(document.text)),
        ):
            edit()
            states.append(look(document))
        for _ in range(2):
            for state in reversed(states[:-1]):
                self.assertTrue(document.undo())
                self.assertEqual(look(document), state)
            self.assertFalse(document.undo())
            for state in states[1:]:
                self.assertTrue(document.redo())
                self.assertEqual(look(document), state)
            self.assertFalse(document.redo())

    def test_an_edit_that_changes_nothing_is_no_step(self):
        document = Document("one two")
        document.style(0, 3, "bold")
        document.insert(7, " three")
        document.undo()
        document.style(1, 3, "bold")
        document.unstyle(3, 7, "bold")
        document.unstyle(0, 3, "italic")
        document.insert(2, "")
        document.delete(2, 2)
        document.style(4, 4, "bold")
        self.assertTrue(document.redo())
        self.assertEqual(document.text, "one two three")
        document.undo()
        self.assertTrue(document.undo())
        self.assertEqual(document.spans(), [])
        self.assertFalse(document.undo())

    def test_what_ends_a_run_of_typing(self):
        document = Document()
        typed(document, 0, "ab")
        document.style(0, 1, "bold")
        typed(document, 2, "cd")
        document.undo()
        self.assertEqual(look(document), ("ab", [(0, 1, "bold")]))
        typed(document, 2, "ef")
        document.undo()
        self.assertEqual(look(document), ("ab", [(0, 1, "bold")]))
        document.redo()
        typed(document, 4, "g")
        document.undo()
        self.assertEqual(document.text, "abef")
        with document.group():
            pass
        typed(document, 4, "h")
        typed(document, 0, "i")
        document.undo()
        self.assertEqual(document.text, "abefh")
        document.undo()
        self.assertEqual(document.text, "abef")

    def test_what_a_run_of_typing_holds(self):
        document = Document()
        typed(document, 0, "ab\ncd")
        document.undo()
        self.assertEqual(document.text, "ab\n")
        document.undo()
        self.assertEqual(document.text, "")
        typed(document, 0, "ab")
        document.insert(1, "")
        document.unstyle(0, 2, "bold")
        typed(document, 2, "cd")
        document.insert(4, "ef")
        typed(document, 6, "g")
        for text in ("abcdef", "abcd", ""):
            document.undo()
            self.assertEqual(document.text, text)

    def test_groups_inside_groups(self):
        document = Document("one")
        with document.group():
            document.insert(3, " two")
            with document.group():
                document.style(0, 3, "bold")
                with self.assertRaises(RuntimeError):
                    document.undo()
            document.insert(7, " three")
            with self.assertRaises(RuntimeError):
                document.undo()
        self.assertTrue(document.undo())
        self.assertEqual(look(document), ("one", []))
        with document.group():
            document.insert(3, "!")
            document.delete(3, 4)
        self.assertTrue(document.redo())
        self.assertEqual(look(document), ("one two three", [(0, 3, "bold")]))
        self.assertFalse(document.redo())

    def test_a_group_that_fails(self):
        document = Document("one two")
        document.style(0, 3, "bold")
        document.insert(7, " three")
        document.undo()
        with self.assertRaises(ValueError), document.group():
            document.insert(0, "zero ")
            document.unstyle(5, 8, "bold")
            document.delete(5, 500)
        self.assertEqual(look(document), ("one two", [(0, 3, "bold")]))
        self.assertTrue(document.redo())
        self.assertEqual(document.text, "one two three")
        document.undo()
        document.undo()
        self.assertEqual(look(document), ("one two", []))
        self.assertFalse(document.undo())

    def test_a_group_that_fails_inside_another(self):
        document = Document("one")
        with document.group():
            document.insert(3, " two")
            try:
                with document.group():
                    document.delete(0, 4)
                    raise KeyError
            except KeyError:
                pass
            self.assertEqual(document.text, "one two")
            document.style(4, 7, "bold")
        self.assertEqual(look(document), ("one two", [(4, 7, "bold")]))
        document.undo()
        self.assertEqual(look(document), ("one", []))
        self.assertFalse(document.undo())

    def test_replace(self):
        document = Document("aaa b aa")
        document.style(1, 5, "bold")
        document.style(7, 8, "italic")
        document.style(6, 7, "code")
        before = look(document)
        self.assertEqual(document.replace("aa", "xyz"), 2)
        self.assertEqual(look(document), ("xyza b xyz", [(3, 6, "bold"), (7, 10, "code")]))
        document.undo()
        self.assertEqual(look(document), before)
        document.redo()
        self.assertEqual(document.replace("xyz", ""), 2)
        self.assertEqual(look(document), ("a b ", [(0, 3, "bold")]))
        with self.assertRaises(ValueError):
            document.replace("", "x")

    def test_replace_beside_styled_text(self):
        document = Document("one two one")
        document.style(0, 8, "bold")
        document.style(8, 9, "italic")
        self.assertEqual(document.replace("one", "one one"), 2)
        self.assertEqual(document.text, "one one two one one")
        self.assertEqual(document.spans(), [(0, 12, "bold"), (12, 19, "italic")])
        document.replace(" two ", "")
        self.assertEqual(document.spans(), [(0, 7, "bold"), (7, 14, "italic")])

    def test_replace_without_a_change_is_no_step(self):
        document = Document("one two")
        document.style(0, 3, "bold")
        document.undo()
        self.assertEqual(document.replace("three", "four"), 0)
        self.assertEqual(document.replace("two", "two"), 1)
        self.assertTrue(document.redo())
        self.assertEqual(document.replace("one", "one"), 1)
        self.assertEqual(document.spans(), [(0, 3, "bold")])
        document.undo()
        self.assertEqual(document.spans(), [])


if __name__ == "__main__":
    unittest.main()
