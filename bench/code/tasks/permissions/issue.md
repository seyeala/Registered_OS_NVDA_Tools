Three things are wanted.

1. We denied a trainee `read` on a folder, and she could still write into it. And somebody who had
   left a team could for days still open what only that team may see. Make the project behave as
   README.md says.

2. Add a method `Policy.explain(user, right, path)`. It returns the statement that decides whether
   `can` says yes or no, as a `Reason(path, who, allowed)`: the folder on which it was made, the
   user or group named in it, and whether it allows. If several statements that say the same decide
   together, it is the one whose `who` comes first by name. If no statement decides, it returns
   `None`. It raises `PolicyError` where `can` does. `Reason` is a frozen dataclass that can be
   imported from `permissions`.

3. Add a method `Policy.visible(user)`. It returns the list of folders that are shown to a user in
   the tree: every folder that the user can `read`, and every folder on the way to one, the root
   included. If the user can read nothing, the list is empty. It is in the order in which a tree is
   printed: a folder is followed by everything inside it before the next folder beside it comes,
   and folders beside each other are sorted by name. An unknown user raises `PolicyError`.
