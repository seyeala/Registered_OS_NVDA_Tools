import unittest

from workflow import Desk, Flow, FlowError, Step


def checked(fields):
    return bool(fields.get("checked"))


FLOW = Flow(
    ["draft", "review", "published", "refused"],
    [
        Step("submit", "draft", "review"),
        Step("return", "review", "draft", roles=("editor", "lawyer")),
        Step("refuse", "review", "refused", needs={"lawyer": 2}),
        Step("publish", "review", "published", guard=checked, needs={"lawyer": 1, "editor": 1}),
    ],
)
USERS = {
    "ann": {"editor", "lawyer"}, "ben": {"lawyer"}, "cat": {"editor"}, "dan": set(),
    "eve": {"lawyer", "editor", "guest"},
}


class HiddenTest(unittest.TestCase):
    def setUp(self):
        self.desk = Desk(FLOW, USERS)

    def paper(self, checked=True, author="dan"):
        paper = self.desk.create(author, text="one", checked=checked)
        self.desk.take(paper, "submit", author)
        return paper

    def refused(self, method, *args, **fields):
        """The call raises and leaves everything as it was."""
        before = self.look(args[0])
        with self.assertRaises(FlowError):
            getattr(self.desk, method)(*args, **fields)
        self.assertEqual(self.look(args[0]), before)

    def look(self, paper):
        return (
            self.now(paper), [(e.number, e.action, e.fields) for e in self.desk.history(paper)]
        )

    def now(self, paper):
        desk = self.desk
        steps = [desk.missing(paper, step) for step in ("refuse", "publish")]
        return desk.state(paper), desk.fields(paper), steps

    def test_every_approval_is_void_after_a_step(self):
        paper = self.paper()
        self.desk.approve(paper, "publish", "cat", "editor")
        self.desk.approve(paper, "refuse", "ben", "lawyer")
        self.desk.take(paper, "return", "ben")
        self.assertEqual(self.now(paper)[2], [{"lawyer": 2}, {"lawyer": 1, "editor": 1}])
        self.desk.take(paper, "submit", "dan")
        self.desk.approve(paper, "refuse", "ann", "lawyer")
        self.assertEqual(self.desk.state(paper), "review")
        self.desk.approve(paper, "refuse", "ben", "lawyer")
        self.assertEqual(self.desk.state(paper), "refused")

    def test_history_keeps_the_old_fields(self):
        paper = self.desk.create("dan", text="one")
        self.desk.edit(paper, "ann", text="two")
        self.desk.edit(paper, "ben", note="n")
        self.assertEqual(
            [(e.user, e.fields) for e in self.desk.history(paper)],
            [("dan", {"text": "one"}), ("ann", {"text": "two"}), ("ben", {"text": "two", "note": "n"})],
        )

    def test_one_person_counts_once(self):
        paper = self.paper()
        self.desk.approve(paper, "publish", "ann", "editor")
        self.refused("approve", paper, "publish", "ann", "lawyer")
        # For another step, or after a change, the same person may approve.
        self.desk.approve(paper, "refuse", "ann", "lawyer")
        self.desk.edit(paper, "dan", text="two")
        self.desk.approve(paper, "publish", "ann", "lawyer")
        self.assertEqual(self.desk.missing(paper, "publish"), {"editor": 1})

    def test_a_guard_stops_the_last_approval(self):
        paper = self.paper(checked=False)
        self.desk.approve(paper, "publish", "ben", "lawyer")
        self.refused("approve", paper, "publish", "cat", "editor")
        self.desk.edit(paper, "dan", checked=True)
        self.desk.approve(paper, "publish", "cat", "editor")
        self.assertEqual(self.desk.state(paper), "review")
        self.desk.approve(paper, "publish", "ben", "lawyer")
        self.assertEqual(self.desk.state(paper), "published")

    def test_undo_goes_back_call_by_call(self):
        paper = self.desk.create("dan", text="one", checked=True)
        seen = []
        calls = [
            ("take", "submit", "dan"), ("approve", "publish", "ann", "editor"),
            ("approve", "refuse", "ben", "lawyer"), ("edit", "cat"),
            ("approve", "publish", "ben", "lawyer"), ("take", "return", "ann"),
        ]
        users = ["dan", "ann", "ben", "cat", "ben", "ann"]
        for name, *args in calls:
            seen.append(self.now(paper))
            fields = {"text": "two", "note": "n"} if name == "edit" else {}
            getattr(self.desk, name)(paper, *args, **fields)
        for user, before in zip(reversed(users), reversed(seen)):
            self.desk.undo(paper, user)
            self.assertEqual(self.now(paper), before)
        self.refused("undo", paper, "dan")
        events = self.desk.history(paper)
        self.assertEqual([e.number for e in events], list(range(1, 14)))
        self.assertEqual([e.action for e in events[1:7]], [call[0] for call in calls])
        self.assertEqual(
            [(e.user, e.action, e.step) for e in events[7:]],
            [(user, "undo", "") for user in reversed(users)],
        )
        self.assertEqual([(e.state, e.fields) for e in events[7:]], [s[:2] for s in reversed(seen)])

    def test_undo_out_of_a_final_state(self):
        paper = self.paper()
        self.desk.approve(paper, "refuse", "ben", "lawyer")
        self.desk.approve(paper, "publish", "ben", "lawyer")
        before = self.now(paper)
        self.desk.approve(paper, "publish", "cat", "editor")
        self.assertEqual(self.desk.state(paper), "published")
        self.desk.undo(paper, "cat")
        self.assertEqual(self.now(paper), before)
        self.refused("approve", paper, "publish", "ben", "editor")
        self.desk.approve(paper, "refuse", "ann", "lawyer")
        self.assertEqual(self.desk.state(paper), "refused")

    def test_new_calls_between_undos(self):
        paper = self.desk.create("dan", text="one")
        self.desk.edit(paper, "ann", text="two")
        self.desk.edit(paper, "ben", text="three")
        self.desk.undo(paper, "ben")
        self.desk.edit(paper, "cat", text="four")
        self.refused("undo", paper, "ben")
        self.desk.undo(paper, "cat")
        self.assertEqual(self.desk.fields(paper), {"text": "two"})
        self.refused("undo", paper, "cat")
        self.desk.undo(paper, "ann")
        self.assertEqual(self.desk.fields(paper), {"text": "one"})
        self.assertEqual(
            [e.fields["text"] for e in self.desk.history(paper)],
            ["one", "two", "three", "two", "four", "two", "one"],
        )

    def test_undo_is_for_who_did_it(self):
        paper, other = self.paper(), self.paper()
        self.desk.approve(paper, "publish", "ann", "editor")
        self.desk.edit(other, "ben", text="two")
        self.refused("undo", paper, "ben")
        self.refused("undo", paper, "nobody")
        with self.assertRaises(FlowError):
            self.desk.undo(99, "ann")
        self.desk.undo(paper, "ann")
        self.assertEqual(self.desk.fields(other)["text"], "two")

    def test_what_waits_for_whom(self):
        first, second = self.paper(), self.paper(author="ann")
        self.desk.create("dan", text="still a draft")
        self.assertEqual(self.desk.waiting_for("eve"), [
            (first, "refuse", "lawyer"), (first, "publish", "editor"), (first, "publish", "lawyer"),
            (second, "refuse", "lawyer"), (second, "publish", "editor"),
            (second, "publish", "lawyer"),
        ])
        self.assertEqual({doc for doc, _, _ in self.desk.waiting_for("ann")}, {first})
        self.assertEqual(self.desk.waiting_for("dan"), [])
        self.desk.approve(first, "publish", "ben", "lawyer")
        self.assertEqual(self.desk.waiting_for("ben"), [
            (first, "refuse", "lawyer"), (second, "refuse", "lawyer"), (second, "publish", "lawyer")
        ])
        self.assertEqual(self.desk.waiting_for("ann"), [
            (first, "refuse", "lawyer"), (first, "publish", "editor")
        ])
        with self.assertRaises(FlowError):
            self.desk.waiting_for("nobody")

    def test_what_waits_heeds_the_guard(self):
        paper = self.paper(checked=False)
        self.assertEqual(len(self.desk.waiting_for("eve")), 3)
        self.desk.approve(paper, "publish", "cat", "editor")
        before = self.look(paper)
        self.assertEqual(self.desk.waiting_for("eve"), [(paper, "refuse", "lawyer")])
        self.assertEqual(self.look(paper), before)
        self.desk.undo(paper, "cat")
        self.assertEqual(len(self.desk.waiting_for("eve")), 3)

    def test_what_waits_can_be_approved(self):
        def fresh():
            self.desk = Desk(FLOW, USERS)
            paper = self.paper(checked=False)
            self.desk.approve(paper, "publish", "cat", "editor")
            self.desk.approve(paper, "refuse", "ann", "lawyer")
            return paper

        for user in USERS:
            fresh()
            waiting = self.desk.waiting_for(user)
            for step in ("refuse", "publish"):
                for role in ("editor", "guest", "lawyer"):
                    paper = fresh()
                    if (paper, step, role) in waiting:
                        self.desk.approve(paper, step, user, role)
                    else:
                        self.refused("approve", paper, step, user, role)


if __name__ == "__main__":
    unittest.main()
