Two things are wanted.

1. We see odd things in production. The monthly report, which is added with a key, ran once and never again.
   Jobs of workers that crashed come back much later than they should when the queue is quiet, and once a
   worker that had hung for hours could still report its job as done. Jobs that were added with a long delay
   jump ahead of others as soon as they are ready. There may be more: make the queue behave as README.md says.

2. Our workers ask the queue every second whether there is something to do. Add a method
   `JobQueue.next_time(now)`, so that they can sleep. It returns the earliest time, `now` or later, at which
   `take` would return a job if nobody called anything on the queue until then, or `None` if `take` would
   return `None` for ever. All that README.md says happens with time alone is to be counted in, such as leases
   that run out and what follows from that for the job and for its group. Asking changes nothing: whatever is
   called afterwards gives what it would have given without the question.
