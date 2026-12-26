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
        self._move(document, found)
        self._record(document, user, "take", step)

    def approve(self, doc_id, step, user, role):
        document, found = self._find(doc_id), self._flow.step(step)
        if role not in self._roles(user):
            raise FlowError(f"{user} is not {role}")
        if found.source != document.state:
            raise FlowError(f"{step} does not lead from {document.state}")
        if user == document.author:
            raise FlowError("authors cannot approve their own documents")
        if role not in document.ballot.missing(found):
            raise FlowError(f"{step} needs no approval from {role}")
        if document.ballot.has(found, user, role):
            raise FlowError(f"{user} has approved {step}")
        document.ballot.add(found, user, role)
        if not document.ballot.missing(found):
            self._move(document, found)
        self._record(document, user, "approve", step)

    # -- how things are -------------------------------------------------------

    def state(self, doc_id):
        return self._find(doc_id).state

    def fields(self, doc_id):
        return dict(self._find(doc_id).fields)

    def missing(self, doc_id, step):
        return self._find(doc_id).ballot.missing(self._flow.step(step))

    def history(self, doc_id):
        return list(self._find(doc_id).history)

    # -- helpers --------------------------------------------------------------

    def _find(self, doc_id):
        if doc_id not in self._documents:
            raise FlowError(f"no document {doc_id}")
        return self._documents[doc_id]

    def _roles(self, user):
        if user not in self._users:
            raise FlowError(f"no user {user!r}")
        return self._users[user]

    def _move(self, document, step):
        if step.source != document.state:
            raise FlowError(f"{step.name} does not lead from {document.state}")
        if not step.allows(document.fields):
            raise FlowError(f"{step.name} is not possible yet")
        document.state = step.target
        document.ballot.clear(step)

    def _record(self, document, user, action, step=""):
        number = len(document.history) + 1
        document.history.append(
            Event(number, user, action, step, document.state, document.fields)
        )
