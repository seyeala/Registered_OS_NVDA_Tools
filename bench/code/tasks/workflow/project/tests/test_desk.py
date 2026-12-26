import unittest

from workflow import Desk, Flow, FlowError, Step

FLOW = Flow(
    ["draft", "review", "published"],
    [
        Step("submit", "draft", "review", guard=lambda fields: bool(fields.get("text"))),
        Step("return", "review", "draft", roles=("editor",)),
        Step("publish", "review", "published", needs={"editor": 1, "lawyer": 1}),
    ],
)
USERS = {"ann": {"editor"}, "ben": {"lawyer"}, "cat": set()}


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.desk = Desk(FLOW, USERS)
        self.paper = self.desk.create("cat", text="Hello")

    def test_the_whole_way(self):
        self.desk.take(self.paper, "submit", "cat")
        self.desk.approve(self.paper, "publish", "ben", "lawyer")
        self.assertEqual(self.desk.missing(self.paper, "publish"), {"editor": 1})
        self.desk.approve(self.paper, "publish", "ann", "editor")
        self.assertEqual(self.desk.state(self.paper), "published")
        actions = [(e.number, e.action, e.step, e.state) for e in self.desk.history(self.paper)]
        self.assertEqual(actions, [
            (1, "create", "", "draft"), (2, "take", "submit", "review"),
            (3, "approve", "publish", "review"), (4, "approve", "publish", "published"),
        ])

    def test_a_guard_says_no(self):
        empty = self.desk.create("cat")
        with self.assertRaises(FlowError):
            self.desk.take(empty, "submit", "cat")
        self.assertEqual(self.desk.state(empty), "draft")

    def test_a_change_makes_approvals_void(self):
        self.desk.take(self.paper, "submit", "cat")
        self.desk.approve(self.paper, "publish", "ben", "lawyer")
        self.desk.edit(self.paper, "cat", text="Hello")
        self.assertEqual(self.desk.missing(self.paper, "publish"), {"editor": 1})
        self.desk.edit(self.paper, "cat", text="Goodbye")
        self.assertEqual(self.desk.missing(self.paper, "publish"), {"editor": 1, "lawyer": 1})

    def test_who_may_not(self):
        with self.assertRaises(FlowError):
            self.desk.take(self.paper, "publish", "ann")
        self.desk.take(self.paper, "submit", "cat")
        for user, role in (("ben", "editor"), ("cat", "editor"), ("dan", "editor")):
            with self.assertRaises(FlowError):
                self.desk.approve(self.paper, "publish", user, role)
        with self.assertRaises(FlowError):
            self.desk.take(self.paper, "return", "ben")


if __name__ == "__main__":
    unittest.main()
