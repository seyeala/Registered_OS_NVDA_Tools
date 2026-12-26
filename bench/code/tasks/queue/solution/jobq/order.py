"""Which job goes first."""

from .model import RUNNING, WAITING


def rank(job, now, aging):
    """The priority of a job, raised by the time it has waited."""
    if aging <= 0:
        return job.priority
    return job.priority + (now - job.ready) // aging


def choose(jobs, now, aging):
    """The job to run next, or None."""
    busy = {job.group for job in jobs if job.state == RUNNING and job.group is not None}
    ready = [
        job
        for job in jobs
        if job.state == WAITING and job.ready <= now and job.group not in busy
    ]
    return min(ready, key=lambda job: (-rank(job, now, aging), job.ready, job.id), default=None)
