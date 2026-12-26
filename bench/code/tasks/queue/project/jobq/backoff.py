"""What becomes of a job that failed."""

from .model import DEAD, WAITING


def pause(failures, base, cap):
    """Seconds until the next try after so many failures."""
    return min(cap, base * 2 ** (failures - 1))


def after_failure(job, moment, base, cap):
    """Puts a job back in the queue, or gives it up."""
    job.failures += 1
    if job.failures > job.retries:
        job.state = DEAD
    else:
        job.state = WAITING
        job.ready = moment + pause(job.failures, base, cap)
