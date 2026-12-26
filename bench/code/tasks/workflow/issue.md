Three things are wanted.

1. A paper that needs two approvals to be published was published with one: it had been sent back to
   its author and handed in again in between. And we no longer trust the history: old entries show
   texts that were only written later. Make the desk behave as README.md says.

2. Add a method `Desk.undo(doc_id, user)`. It takes back the newest call for this document that is
   not taken back yet, whether that was an `edit`, a `take` or an `approve`: state, fields and
   collected approvals (those for other steps too) are again exactly as they were before that call.
   Calling it again takes back the call before that one, and so on; new calls may come in between.
   Only the user who made the call may take it back, and the creation cannot be taken back; otherwise
   `FlowError` is raised. Undoing works in final states too. An undo is recorded in the history like
   any other call, with the action `"undo"` and an empty step, and nothing disappears from the
   history. An undo is not itself something that `undo` takes back.

3. Add a method `Desk.waiting_for(user)`. It returns a list of `(document id, step name, role)`: all
   those with which this user could call `approve` right now without a `FlowError`. Sort by document
   id, then by the order of the steps in the flow, then by role name. An unknown user raises
   `FlowError`. Asking changes nothing.
