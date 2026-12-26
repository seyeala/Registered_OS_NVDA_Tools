# jobq

A queue of jobs for workers that may fail or vanish. It has no clock: every method that depends on the
time is given `now`, in whole seconds, and `now` never goes back from one call to the next.

- `JobQueue(lease=60, base=10, cap=600, aging=0)` makes an empty queue.
- `add(name, now, priority=0, delay=0, retries=3, group=None, key=None)` adds a job and returns its id. The
  job is ready from `now + delay` on. Ids are 1, 2, 3 and so on, in the order in which jobs are added.
  - A `key` stands for one piece of work. While a job with the same key is waiting or running, nothing is
    added: the id of that job is returned, and its priority becomes the higher of its own and the new one.
    All else about it stays. Once that job is done or dead, the key is free for a new job.
- `take(now)` gives a waiting job that is ready to a worker and returns its id, or `None` if there is none to
  give. Of the jobs of one `group` only one runs at a time; the others are passed over meanwhile. Jobs without a
  group do not hold each other up.
  - The job with the highest rank goes first; of those with the same rank the one that has been ready for
    longest, then the one with the lowest id.
  - The rank is the priority, plus 1 for every full `aging` seconds since the job became ready. With `aging=0`
    it is just the priority. Time before a job is ready does not count, and after a failure the
    counting begins anew when the job is ready again.
- `done(id, now)` ends a running job. `fail(id, now)` says that it failed. Both raise `JobError` if the job is
  not running.
- After its n-th failure a job is ready again `base * 2 ** (n - 1)` seconds later, but at most `cap` seconds
  later. A job that has failed more than `retries` times is dead instead and never runs again.
- A worker has a job for `lease` seconds. If the job was taken at `t` and has been neither done nor failed before
  `t + lease`, it fails at the moment `t + lease`, exactly as if `fail` had been called then, whenever
  the queue is next asked for anything. A worker that calls `done` or `fail` at `t + lease` or later is too late:
  the job is not running any more.
- `state(id, now)` is `waiting` (ready or not), `running`, `done` or `dead`. An unknown id raises `JobError`
  here as in every method.
