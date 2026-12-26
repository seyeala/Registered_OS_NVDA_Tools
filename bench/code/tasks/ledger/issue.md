Two things are wanted.

1. The accountant does not trust the books any more. Closing January in the middle of February took
   sales of February along, and after the closing the profit of January is shown as 0. Somebody corrected
   a mistake on the very day that had just been closed. Entry numbers are missing here and there, which the tax
   office does not like. A balance on the screen now and then does not include the entry just posted. And a
   correction that was itself a mistake, and taken back, could not be made again properly. Make the books
   behave as README.md says; there may be more than what is told here.

2. Add a method `Ledger.reopen()` that takes back the last closing that has not been taken back yet.
   - The days are open again that were open before that closing; days closed by an earlier closing stay
     closed. Calling `reopen` again takes back that earlier one.
   - Nothing is removed: if that closing had made an entry, `reopen` adds one of kind `reopening`, on the
     same day, with the same lines and opposite amounts, and returns it. It gets the next number like any
     entry. If the closing had made no entry, `reopen` adds none and returns `None`.
   - If there is no closing left to take back, it raises `LedgerError`.
   - Entries of kind `reopening` cannot be reversed, and like closing entries they do not change what
     `profit` gives.
   - Afterwards days can be closed again with `close`, up to the same day or any other open one.
