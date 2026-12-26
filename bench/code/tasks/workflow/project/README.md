# workflow

Documents that go from state to state, some steps only after several people have approved.

## Flow

`Flow(states, steps)` describes the way of a document. The first state is the one in which it starts.
A `Step` has a `name`, unique in the flow, the state it leads from (`source`) and to (`target`), and:

- `guard`: a function that is given the document's fields and says whether the step may be made; with
  `None` it always may;
- `roles`: for a step without `needs`, the roles of which the user must have one to take it; if empty,
  every user may;
- `needs`: a dictionary from role to the number of approvals wanted from that role. Such a step is
  not taken but approved, and is made when all approvals are there.

A state from which no step leads is final.

## Desk

`Desk(flow, users)` keeps the documents; `users` is a dictionary from user name to a set of roles.

- `create(user, **fields)` makes a document and returns its id: 1, 2, 3 and so on. That user is its
  author.
- `edit(doc_id, user, **fields)` sets the given fields and leaves the others. Any user may do it, but
  not in a final state. If this changes the value of a field, all approvals collected for the
  document are void, because they were given for something else.
- `take(doc_id, step, user)` makes a step without `needs`.
- `approve(doc_id, step, user, role)` gives an approval for a step with `needs`. The user must have the
  role, the step must still need an approval from that role, and authors cannot approve their own
  documents. One person counts once: who has approved a step cannot approve it again, in another role
  either, as long as that approval is not void. Approvals for several steps that lead from the same
  state are collected side by side. With the last approval that a step needs its guard is asked, and
  the step is made.
- Whenever a document changes its state, all approvals collected for it are void.
- `state(doc_id)`, `fields(doc_id)` and `missing(doc_id, step)` say how things are; `missing` gives the
  number of approvals still wanted for each role that has any left to give.

`FlowError` is raised for an unknown user, document or step, a step that does not lead from the
document's state, a guard that says no, and everything else that is not allowed above. A call that
raises it changes nothing: neither state nor fields, approvals or history.

## History

`history(doc_id)` lists one `Event` for each call of `create`, `edit`, `take` and `approve` that
succeeded, oldest first: `number` (1, 2, 3 and so on for each document), `user`, `action` (the name of
the method), `step` (empty for `create` and `edit`), and the `state` and `fields` that the document had
right after the call.
