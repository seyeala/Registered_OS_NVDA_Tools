import unittest

from permissions import Directory, Policy, PolicyError

ROLES = {"reader": {"read"}, "author": {"write"}, "owner": {"manage", "share"}}


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.people = Directory()
        for user in ("ann", "ben", "cat"):
            self.people.add_user(user)
        for group in ("staff", "board"):
            self.people.add_group(group)
        self.people.join("staff", "ann")
        self.people.join("staff", "board")
        self.people.join("board", "ben")
        self.policy = Policy(self.people, ROLES)
        for path in ("/plans", "/plans/2024", "/staff"):
            self.policy.add_folder(path)

    def test_roles_reach_down(self):
        self.policy.grant("/plans", "staff", "author")
        for user, wanted in (("ann", True), ("ben", True), ("cat", False)):
            self.assertIs(self.policy.can(user, "read", "/plans/2024"), wanted)
        self.assertFalse(self.policy.can("ann", "manage", "/plans/2024"))
        self.assertFalse(self.policy.can("ann", "read", "/staff"))

    def test_the_nearest_folder_decides(self):
        self.policy.grant("/", "staff", "reader")
        self.policy.deny("/plans", "ann", "read")
        self.policy.grant("/plans/2024", "staff", "reader")
        answers = [self.policy.can("ann", "read", p) for p in ("/", "/plans", "/plans/2024")]
        self.assertEqual(answers, [True, False, True])

    def test_the_user_goes_before_groups(self):
        self.policy.deny("/plans", "staff", "read")
        self.policy.grant("/plans", "ann", "reader")
        self.assertTrue(self.policy.can("ann", "read", "/plans"))
        self.policy.revoke("/plans", "ann")
        self.assertFalse(self.policy.can("ann", "read", "/plans"))

    def test_a_seal(self):
        self.policy.grant("/", "staff", "reader")
        self.policy.seal("/plans")
        self.assertFalse(self.policy.can("ann", "read", "/plans/2024"))
        self.policy.unseal("/plans")
        self.assertTrue(self.policy.can("ann", "read", "/plans/2024"))

    def test_moving_a_folder(self):
        self.policy.grant("/plans/2024", "cat", "reader")
        self.policy.move_folder("/plans", "/staff/plans")
        self.assertTrue(self.policy.can("cat", "read", "/staff/plans/2024"))
        with self.assertRaises(PolicyError):
            self.policy.can("cat", "read", "/plans")

    def test_somebody_leaves(self):
        self.policy.grant("/", "staff", "reader")
        self.assertTrue(self.policy.can("ann", "read", "/"))
        self.people.leave("staff", "ann")
        self.assertFalse(self.policy.can("ann", "read", "/"))


if __name__ == "__main__":
    unittest.main()
