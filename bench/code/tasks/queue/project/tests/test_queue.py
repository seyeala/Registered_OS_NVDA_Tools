import unittest

from jobq import JobError, JobQueue


class QueueTest(unittest.TestCase):
    def test_priority_then_age(self):
        queue = JobQueue()
        low, high, other = (queue.add("mail", 0, priority=p) for p in (1, 5, 5))
        self.assertEqual([queue.take(0) for _ in range(4)], [high, other, low, None])

    def test_a_delay(self):
        queue = JobQueue()
        job = queue.add("mail", 0, delay=30)
        self.assertIsNone(queue.take(29))
        self.assertEqual(queue.take(30), job)

    def test_retries(self):
        queue = JobQueue(base=10, cap=15)
        job = queue.add("mail", 0, retries=2)
        for now, again in ((0, 10), (10, 25)):
            self.assertEqual(queue.take(now), job)
            queue.fail(job, now)
            self.assertIsNone(queue.take(again - 1))
        queue.take(25)
        queue.fail(job, 26)
        self.assertEqual(queue.state(job, 26), "dead")

    def test_a_group_runs_one_at_a_time(self):
        queue = JobQueue()
        first, second = (queue.add("sync", 0, group="disk") for _ in range(2))
        free = queue.add("mail", 0)
        self.assertEqual([queue.take(0), queue.take(0), queue.take(0)], [first, free, None])
        queue.done(first, 5)
        self.assertEqual(queue.take(5), second)

    def test_a_key(self):
        queue = JobQueue()
        job = queue.add("report", 0, key="march")
        self.assertEqual(queue.add("report", 1, priority=3, key="march"), job)
        self.assertNotEqual(queue.add("report", 1, key="april"), job)

    def test_a_worker_that_vanished(self):
        queue = JobQueue(lease=60)
        job = queue.add("mail", 0)
        queue.take(0)
        self.assertEqual(queue.state(job, 59), "running")
        self.assertEqual(queue.state(job, 100), "waiting")
        with self.assertRaises(JobError):
            queue.done(job, 100)


if __name__ == "__main__":
    unittest.main()
