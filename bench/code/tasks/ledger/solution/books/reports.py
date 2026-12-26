"""Reports on a ledger."""

from .model import YEARLY


def profit(ledger, first, last):
    """Income minus expenses in some days."""
    out = 0
    for entry in ledger.entries():
        if first <= entry.day <= last and entry.kind not in ("closing", "reopening"):
            for name, amount in entry.lines:
                if ledger.accounts[name].kind in YEARLY:
                    out -= amount
    return out


def trial_balance(ledger, day=None):
    """The accounts that have a balance."""
    balances = [(name, ledger.balance(name, day)) for name in ledger.accounts]
    return [(name, balance) for name, balance in balances if balance]
