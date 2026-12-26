"""States and the steps between them."""

from .model import FlowError


class Flow:
    def __init__(self, states, steps):
        self.states = tuple(states)
        self.steps = tuple(steps)
        self._by_name = {step.name: step for step in self.steps}
        if not self.states:
            raise FlowError("a flow needs a state")
        if len(self._by_name) < len(self.steps):
            raise FlowError("two steps have the same name")
        for step in self.steps:
            if step.source not in self.states or step.target not in self.states:
                raise FlowError(f"step {step.name} has an unknown state")

    @property
    def start(self):
        return self.states[0]

    def step(self, name):
        if name not in self._by_name:
            raise FlowError(f"no step {name!r}")
        return self._by_name[name]

    def leading_from(self, state):
        return [step for step in self.steps if step.source == state]

    def is_final(self, state):
        return not self.leading_from(state)
