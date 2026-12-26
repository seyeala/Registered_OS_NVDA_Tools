"""The desk: all documents and what is done with them."""

from .model import Document, Event, FlowError


class Desk:
    def __init__(self, flow, users):
        self._flow = flow
        self._users = {name: frozenset(roles) for name, roles in users.items()}
        self._documents = {}

    # -- what is done ---------------------------------------------------------

    def create(self, user, **fields):
        self._roles(user)
        document = Document(len(self._documents) + 1, user, self._flow.start, fields)
        self._documents[document.id] = document
        self._record(document, user, "create")
        return document.id

    def edit(self, doc_id, user, **fields):
        document = self._find(doc_id)
        self._roles(user)
        if self._flow.is_final(document.state):
            raise FlowError(f"document {doc_id} is final")
        self._remember(document, user)
        if any(name not in document.fields or document.fields[name] != value
               for name, value in fields.items()):
            document.ballot.clear()
        document.fields.update(fields)
        self._record(document, user, "edit")

    def take(self, doc_id, step, user):
        document, found = self._find(doc_id), self._flow.step(step)
        roles = self._roles(user)
        if found.needs:
            raise FlowError(f"{step} needs approvals")
        if found.roles and not roles.intersection(found.roles):
            raise FlowError(f"{user} may not {step}")
        self._check(document, found)
        self._remember(document, user)
        self._move(document, found)
        self._record(document, user, "take", step)

    def approve(self, doc_id, step, user, role):
        document, found = self._find(doc_id), self._flow.step(step)
        self._check_approval(document, found, user, role)
        self._remember(document, user)
        document.ballot.add(found, user, role)
        if not document.ballot.missing(found):
            self._move(document, found)
        self._record(document, user, "approve", step)

    def undo(self, doc_id, user):
        document = self._find(doc_id)
        self._roles(user)
        if not document.before:
            raise FlowError("there is nothing to undo")
        if document.before[-1][0] != user:
            raise FlowError(f"{user} did not do this")
        _, document.state, document.fields, document.ballot = document.before.pop()
        self._record(document, user, "undo")

    # -- how things are -------------------------------------------------------

    def waiting_for(self, user):
        out = []
        roles = sorted(self._roles(user))
        for doc_id, document in sorted(self._documents.items()):
            for step in self._flow.leading_from(document.state):
                for role in roles:
                    try:
                        self._check_approval(document, step, user, role)
                    except FlowError:
                        continue
                    out.append((doc_id, step.name, role))
        return out

    def state(self, doc_id):
        return self._find(doc_id).state

    def fields(self, doc_id):
        return dict(self._find(doc_id).fields)

    def missing(self, doc_id, step):
        return self._find(doc_id).ballot.missing(self._flow.step(step))

    def history(self, doc_id):
        return list(self._find(doc_id).history)

    # -- helpers --------------------------------------------------------------

    def _check_approval(self, document, step, user, role):
        if role not in self._roles(user):
            raise FlowError(f"{user} is not {role}")
        if step.source != document.state:
            raise FlowError(f"{step.name} does not lead from {document.state}")
        if user == document.author:
            raise FlowError("authors cannot approve their own documents")
        missing = document.ballot.missing(step)
        if role not in missing:
            raise FlowError(f"{step.name} needs no approval from {role}")
        if document.ballot.has(step, user):
            raise FlowError(f"{user} has approved {step.name}")
        if missing == {role: 1}:
            self._check(document, step)

    def _find(self, doc_id):
        if doc_id not in self._documents:
            raise FlowError(f"no document {doc_id}")
        return self._documents[doc_id]

    def _roles(self, user):
        if user not in self._users:
            raise FlowError(f"no user {user!r}")
        return self._users[user]

    def _check(self, document, step):
        if step.source != document.state:
            raise FlowError(f"{step.name} does not lead from {document.state}")
        if not step.allows(document.fields):
            raise FlowError(f"{step.name} is not possible yet")

    def _move(self, document, step):
        document.state = step.target
        document.ballot.clear()

    def _remember(self, document, user):
        document.before.append(
            (user, document.state, dict(document.fields), document.ballot.copy())
        )

    def _record(self, document, user, action, step=""):
        number = len(document.history) + 1
        document.history.append(
            Event(number, user, action, step, document.state, dict(document.fields))
        )
