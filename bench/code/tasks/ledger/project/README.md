# books

Double-entry bookkeeping. Days are whole numbers, amounts are whole cents.

- An `Account` has a name and a kind: `asset`, `expense`, `liability`, `equity` or `income`. A
  `Ledger` is made from its accounts and the name of the one, of kind `equity`, that keeps retained
  profits.
- An `Entry` has a number, a day, a text and lines `(account name, amount)`. A positive amount is a
  debit, a negative one a credit. `Entry.kind` is `normal`, `reversal` or `closing`.
- `Ledger.post(day, text, lines)` adds a normal entry and returns it. It raises `LedgerError` if there
  are fewer than two lines, an amount is 0, an account is unknown, the amounts do not add up to 0, or
  the day is closed. Entries are numbered 1, 2, 3 and so on without gaps, in the order in which they
  are posted, whatever their kind and day. Whatever raises `LedgerError` changes nothing, the next
  number included.
- An entry never changes and is never removed, whatever the caller does later with the list of lines
  it gave.
- `Ledger.reverse(number, day=None)` adds an entry of kind `reversal` with the same lines and opposite
  amounts, and returns it.
  - Without `day` it is dated like the entry it reverses or, if that day is closed, on the first day
    that is open. A given `day` must be open and not before the day of that entry.
  - An entry stands as long as there is no reversal of it that stands, and only an entry that stands can
    be reversed. This holds for reversals too: when a reversal is itself reversed, the entry it had
    undone stands again and can be reversed again.
  - Closing entries cannot be reversed. An unknown number raises `LedgerError` like all of the above.
- `Ledger.close(day)` closes all days up to and including `day`: nothing can be posted there any more. It
  first adds an entry of kind `closing`, dated `day`, that brings the balance every income and expense
  account has at the end of that day to 0 and puts the difference into retained profits. Entries of
  later days may exist already and are left out of this. Accounts with a balance of 0 get no line, nor do
  retained profits if the difference is 0. `close` returns the entry, or `None` if no account needs a
  line; the days are closed all the same. A day that is closed already raises `LedgerError`.
- `Ledger.entries()` lists all entries by day, those of a day by number.
- `Ledger.balance(name, day=None)` is the sum of an account's amounts up to the end of `day`, or of all of
  them. It is positive for a debit balance, whatever the kind of the account.
- `profit(ledger, first, last)` is income minus expenses in the days from `first` to `last`, both
  included. It is what the business earned, so closing a period does not change it.
- `trial_balance(ledger, day=None)` lists `(name, balance)` for the accounts whose balance is not 0, in
  the order in which the ledger was given its accounts.
