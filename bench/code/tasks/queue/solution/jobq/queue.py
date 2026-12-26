"""The queue."""

from copy import deepcopy

from .backoff import after_failure
from .model import DONE, RUNNING, WAITING, Job, JobError
from .order import choose


class JobQueue:
    def __init__(self, lease=60, base=10, cap=600, aging=0):
        self._lease = lease
        self._base = base
        self._cap = cap
        self._aging = aging
        self._jobs = {}
        self._keys = {}

    def add(self, name, now, priority=0, delay=0, retries=3, group=None, key=None):
        self._settle(now)
        if key is not None and key in self._keys:
            job = self._jobs[self._keys[key]]
            if job.state in (WAITING, RUNNING):
                job.priority = max(job.priority, priority)
                return job.id
        job = Job(len(self._jobs) + 1, name, priority, retries, group, key, now, now + delay)
        self._jobs[job.id] = job
        if key is not None:
            self._keys[key] = job.id
        return job.id

    def take(self, now):
        self._settle(now)
        job = choose(self._jobs.values(), now, self._aging)
        if job is None:
            return None
        job.state = RUNNING
        job.lease_end = now + self._lease
        return job.id

    def done(self, id, now):
        self._settle(now)
        self._running(id).state = DONE

    def fail(self, id, now):
        self._settle(now)
        after_failure(self._running(id), now, self._base, self._cap)

    def state(self, id, now):
        self._settle(now)
        return self._job(id).state

    def next_time(self, now):
        """The earliest time from `now` on at which `take` would give a job, or None."""
        later = deepcopy(self)
        while True:
            later._settle(now)
            jobs = later._jobs.values()
            if choose(jobs, now, later._aging):
                return now
            times = [job.lease_end for job in jobs if job.state == RUNNING]
            times += [job.ready for job in jobs if job.state == WAITING and job.ready > now]
            if not times:
                return None
            now = min(times)

    def _job(self, id):
        if id not in self._jobs:
            raise JobError(f"no job {id}")
        return self._jobs[id]

    def _running(self, id):
        job = self._job(id)
        if job.state != RUNNING:
            raise JobError(f"job {id} is {job.state}")
        return job

    def _settle(self, now):
        """Fails the jobs whose workers have vanished."""
        for job in self._jobs.values():
            if job.state == RUNNING and job.lease_end <= now:
                after_failure(job, job.lease_end, self._base, self._cap)
