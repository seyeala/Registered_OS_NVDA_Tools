import unittest

import permissions
from permissions import Directory, Policy, PolicyError

ROLES = {
    "reader": {"read"}, "author": {"write"}, "owner": {"manage"}, "guide": {"share", "read"}
}
LADDER = ("read", "write", "manage")


def reason(path, who, allowed):
    return permissions.Reason(path, who, allowed)


class HiddenTest(unittest.TestCase):
    def setUp(self):
        self.people = Directory()
        for user in ("ann", "ben", "cat"):
            self.people.add_user(user)
        for group in ("staff", "board", "all", "guests"):
            self.people.add_group(group)
        self.policy = Policy(self.people, ROLES)
        for path in ("/a", "/a/b", "/a/b/c", "/a-b", "/ab", "/ab/x", "/z"):
            self.policy.add_folder(path)

    def answers(self, user, path, rights=LADDER):
        return [self.policy.can(user, right, path) for right in rights]

    def test_a_denial_reaches_up_the_ladder(self):
        self.policy.grant("/", "ann", "owner")
        for right, wanted in (
            ("read", [False, False, False]), ("write", [True, False, False]),
            ("manage", [True, True, False]), ("share", [True, True, True]),
        ):
            self.policy.deny("/a", "ann", right)
            self.assertEqual(self.answers("ann", "/a/b"), wanted)
            self.policy.revoke("/a", "ann")

    def test_a_nearer_role_and_a_farther_denial(self):
        self.policy.deny("/", "ann", "read")
        self.policy.grant("/a", "ann", "author")
        self.assertEqual(self.answers("ann", "/a"), [True, True, False])
        self.policy.deny("/a/b", "ann", "write")
        self.assertEqual(self.answers("ann", "/a/b/c"), [True, False, False])

    def test_a_group_leaves_a_group(self):
        self.people.join("staff", "ann")
        self.people.join("board", "staff")
        self.policy.grant("/a", "all", "reader")
        self.assertFalse(self.policy.can("ann", "read", "/a"))
        self.people.join("all", "board")
        self.assertTrue(self.policy.can("ann", "read", "/a"))
        self.people.leave("board", "staff")
        self.assertFalse(self.policy.can("ann", "read", "/a"))

    def test_groups_in_a_circle(self):
        for group, member in (("staff", "board"), ("board", "all"), ("all", "staff")):
            self.people.join(group, member)
        self.people.join("staff", "ann")
        self.people.join("all", "ben")
        self.policy.grant("/a", "board", "reader")
        self.assertTrue(self.policy.can("ann", "read", "/a"))
        self.assertTrue(self.policy.can("ben", "read", "/a"))
        self.people.leave("all", "staff")
        self.assertFalse(self.policy.can("ann", "read", "/a"))
        self.assertTrue(self.policy.can("ben", "read", "/a"))

    def test_moving_leaves_folders_with_a_similar_name(self):
        self.policy.grant("/a", "ann", "reader")
        self.policy.grant("/ab", "ben", "reader")
        self.policy.grant("/a/b", "cat", "author")
        self.policy.seal("/a/b")
        self.policy.move_folder("/a", "/z/new")
        self.assertEqual(self.policy.visible("ben"), ["/", "/ab", "/ab/x"])
        self.assertEqual(self.policy.visible("ann"), ["/", "/z", "/z/new"])
        self.assertEqual(self.answers("cat", "/z/new/b/c"), [True, True, False])
        self.policy.add_folder("/a")
        self.assertFalse(self.policy.can("ann", "read", "/a"))
        with self.assertRaises(PolicyError):
            self.policy.can("cat", "read", "/a/b")

    def test_seals_do_not_stop_manage(self):
        self.policy.grant("/", "ann", "owner")
        self.policy.grant("/", "ann", "guide")
        self.policy.grant("/a", "ben", "reader")
        self.policy.seal("/a")
        for path in ("/a", "/a/b/c"):
            self.assertEqual(self.answers("ann", path), [False, False, True])
            self.assertFalse(self.policy.can("ann", "share", path))
            self.assertTrue(self.policy.can("ben", "read", path))
        self.assertEqual(self.policy.explain("ann", "manage", "/a/b/c"), reason("/", "ann", True))
        self.assertIsNone(self.policy.explain("ann", "read", "/a/b/c"))
        # What is denied above the seal is denied, if it is manage that is asked for.
        self.policy.add_folder("/a/b/c/d")
        self.policy.deny("/a", "ann", "write")
        self.policy.seal("/a/b/c")
        self.assertEqual(
            self.policy.explain("ann", "manage", "/a/b/c/d"), reason("/a", "ann", False)
        )

    def test_which_statement_decides(self):
        for group in ("staff", "board", "all"):
            self.people.join(group, "ann")
        self.people.join("guests", "all")
        explain = self.policy.explain
        self.assertIsNone(explain("ann", "read", "/a/b"))
        self.policy.grant("/a", "staff", "author")
        self.policy.grant("/a", "guests", "guide")
        self.assertEqual(explain("ann", "read", "/a/b"), reason("/a", "guests", True))
        self.assertEqual(explain("ann", "write", "/a/b"), reason("/a", "staff", True))
        self.assertEqual(explain("ann", "share", "/a/b"), reason("/a", "guests", True))
        self.policy.deny("/a", "staff", "read")
        self.assertEqual(explain("ann", "read", "/a/b"), reason("/a", "staff", False))
        self.policy.deny("/a", "board", "write")
        self.assertEqual(explain("ann", "read", "/a/b"), reason("/a", "staff", False))
        self.assertEqual(explain("ann", "write", "/a/b"), reason("/a", "board", False))
        self.policy.grant("/a", "ann", "reader")
        self.assertEqual(explain("ann", "read", "/a/b"), reason("/a", "ann", True))
        self.assertEqual(explain("ann", "write", "/a/b"), reason("/a", "board", False))
        self.policy.grant("/a/b", "all", "reader")
        self.assertEqual(explain("ann", "read", "/a/b"), reason("/a/b", "all", True))

    def test_explain_and_can_agree(self):
        self.people.join("staff", "ann")
        self.people.join("staff", "ben")
        self.policy.grant("/", "staff", "owner")
        self.policy.deny("/a", "ben", "write")
        self.policy.seal("/a/b")
        self.policy.grant("/a/b", "staff", "guide")
        self.policy.deny("/a/b/c", "staff", "read")
        for user in ("ann", "ben", "cat"):
            for path in ("/", "/a", "/a/b", "/a/b/c", "/z"):
                for right in (*LADDER, "share"):
                    why = self.policy.explain(user, right, path)
                    self.assertIs(
                        self.policy.can(user, right, path), why is not None and why.allowed
                    )
        self.assertEqual(self.answers("ben", "/a/b"), [True, False, False])
        self.assertEqual(self.answers("ann", "/a/b"), [True, False, True])
        self.assertEqual(self.answers("ann", "/a/b/c"), [False, False, False])

    def test_visible_in_the_order_of_the_tree(self):
        self.policy.grant("/", "ann", "reader")
        self.assertEqual(
            self.policy.visible("ann"),
            ["/", "/a", "/a/b", "/a/b/c", "/a-b", "/ab", "/ab/x", "/z"],
        )

    def test_visible_shows_the_way(self):
        self.policy.grant("/", "ann", "reader")
        self.policy.deny("/a", "ann", "read")
        self.policy.deny("/ab", "ann", "read")
        self.policy.grant("/a/b/c", "ann", "author")
        self.policy.seal("/z")
        self.assertEqual(self.policy.visible("ann"), ["/", "/a", "/a/b", "/a/b/c", "/a-b"])
        self.assertEqual(self.policy.visible("ben"), [])
        self.policy.grant("/ab/x", "ben", "guide")
        self.assertEqual(self.policy.visible("ben"), ["/", "/ab", "/ab/x"])

    def test_unknown_things(self):
        for user, path in (("dan", "/a"), ("staff", "/a"), ("ann", "/b")):
            for method in (self.policy.can, self.policy.explain):
                with self.assertRaises(PolicyError):
                    method(user, "read", path)
        for user in ("dan", "staff"):
            with self.assertRaises(PolicyError):
                self.policy.visible(user)


if __name__ == "__main__":
    unittest.main()
