import unittest

from jobq import JobError, JobQueue


class HiddenTest(unittest.TestCase):
    def test_a_key_is_free_again(self):
        queue = JobQueue(lease=60)
        first = queue.add("report", 0, key="k", retries=0)
        self.assertEqual(queue.take(0), first)
        self.assertEqual(queue.add("report", 1, key="k"), first)
        queue.done(first, 2)
        second = queue.add("report", 3, key="k", retries=0)
        self.assertEqual(second, 2)
        self.assertEqual(queue.take(3), second)
        third = queue.add("report", 63, key="k")
        self.assertEqual(third, 3)
        self.assertEqual(queue.state(second, 63), "dead")
        self.assertEqual(queue.add("report", 64, key="k"), third)

    def test_a_key_keeps_the_higher_priority(self):
        queue = JobQueue()
        job = queue.add("report", 0, priority=5, key="k", delay=10)
        self.assertEqual(queue.add("report", 0, priority=1, key="k"), job)
        other = queue.add("mail", 0, priority=3)
        last = queue.add("mail", 0, priority=9)
        self.assertEqual(queue.add("report", 5, priority=7, key="k", delay=50), job)
        self.assertEqual([queue.take(10) for _ in range(3)], [last, job, other])
        queue = JobQueue()
        job = queue.add("report", 0, priority=5, key="k")
        queue.add("report", 0, priority=1, key="k")
        queue.add("mail", 0, priority=3)
        self.assertEqual(queue.take(0), job)

    def test_a_lease_ends_at_its_very_second(self):
        for call in ("done", "fail"):
            queue = JobQueue(lease=60)
            job = queue.add("mail", 0)
            queue.take(5)
            with self.assertRaises(JobError):
                getattr(queue, call)(job, 65)
            self.assertEqual(queue.state(job, 65), "waiting")
        queue = JobQueue(lease=60)
        job = queue.add("mail", 0)
        queue.take(5)
        queue.done(job, 64)
        self.assertEqual(queue.state(job, 65), "done")

    def test_the_pause_counts_from_the_end_of_the_lease(self):
        queue = JobQueue(lease=60, base=10)
        job = queue.add("mail", 0)
        queue.take(0)
        self.assertEqual(queue.take(500), job)
        self.assertEqual(queue.state(job, 559), "running")
        self.assertIsNone(queue.take(579))
        self.assertEqual(queue.take(580), job)

    def test_a_late_worker_costs_one_failure(self):
        queue = JobQueue(lease=60, base=10)
        job = queue.add("mail", 0, retries=1)
        queue.take(0)
        with self.assertRaises(JobError):
            queue.fail(job, 1000)
        self.assertEqual(queue.take(1000), job)
        with self.assertRaises(JobError):
            queue.done(job, 1060)
        self.assertEqual(queue.state(job, 1060), "dead")
        self.assertIsNone(queue.take(9999))

    def test_a_group_is_free_when_the_lease_ends(self):
        queue = JobQueue(lease=60)
        queue.add("sync", 0, group="disk", priority=9)
        second = queue.add("sync", 0, group="disk")
        queue.take(0)
        self.assertIsNone(queue.take(59))
        self.assertEqual(queue.take(60), second)

    def test_a_delay_does_not_raise_the_rank(self):
        queue = JobQueue(aging=10)
        late = queue.add("mail", 0, delay=100)
        early = queue.add("mail", 85)
        self.assertEqual([queue.take(100), queue.take(100)], [early, late])
        queue = JobQueue(aging=10)
        old = queue.add("mail", 0)
        new = queue.add("mail", 20, priority=2)
        self.assertEqual([queue.take(29), queue.take(29)], [old, new])
        queue = JobQueue(aging=10)
        queue.add("mail", 1)
        new = queue.add("mail", 20, priority=2)
        self.assertEqual(queue.take(20), new)

    def test_the_rank_begins_anew_after_a_failure(self):
        queue = JobQueue(base=10, aging=10)
        first = queue.add("mail", 0)
        queue.take(0)
        queue.fail(first, 50)
        second = queue.add("mail", 50, priority=1)
        self.assertEqual([queue.take(65), queue.take(65)], [second, first])

    def test_the_longest_ready_goes_first(self):
        queue = JobQueue()
        ids = [queue.add("mail", 0, delay=delay) for delay in (30, 10, 20, 10)]
        self.assertEqual(
            [queue.take(40) for _ in ids], [ids[1], ids[3], ids[2], ids[0]]
        )

    def test_next_time_of_waiting_jobs(self):
        queue = JobQueue()
        self.assertIsNone(queue.next_time(0))
        queue.add("mail", 0, delay=30, priority=5)
        job = queue.add("mail", 0, delay=20)
        self.assertEqual([queue.next_time(now) for now in (0, 19, 20, 25)], [20, 20, 20, 25])
        queue.take(25)
        queue.done(job, 26)
        self.assertEqual(queue.next_time(26), 30)
        queue.done(queue.take(30), 31)
        self.assertIsNone(queue.next_time(31))

    def test_next_time_after_a_lease(self):
        queue = JobQueue(lease=60, base=10, cap=15)
        job = queue.add("mail", 0, retries=2)
        queue.take(0)
        self.assertEqual([queue.next_time(now) for now in (0, 60, 69, 80)], [70, 70, 70, 80])
        self.assertEqual(queue.take(80), job)
        self.assertEqual(queue.next_time(81), 155)
        self.assertEqual(queue.take(155), job)
        self.assertIsNone(queue.next_time(156))
        self.assertIsNone(queue.next_time(300))

    def test_next_time_with_groups(self):
        queue = JobQueue(lease=60, base=100)
        first = queue.add("sync", 0, group="disk")
        second = queue.add("sync", 0, group="disk", delay=20)
        queue.add("sync", 0, group="disk", delay=90)
        self.assertEqual(queue.take(0), first)
        self.assertEqual(queue.next_time(0), 60)
        self.assertEqual(queue.next_time(30), 60)
        queue.add("mail", 30, delay=25)
        self.assertEqual(queue.next_time(30), 55)
        self.assertEqual(queue.take(55), 4)
        queue.done(4, 56)
        self.assertEqual(queue.take(60), second)
        self.assertEqual(queue.next_time(60), 120)

    def test_next_time_of_a_group_that_waits_longer(self):
        queue = JobQueue(lease=60, base=100)
        queue.add("sync", 0, group="disk", retries=0)
        queue.add("sync", 0, group="disk", delay=75)
        queue.take(0)
        self.assertEqual(queue.next_time(0), 75)

    def test_asking_changes_nothing(self):
        queue = JobQueue(lease=60, base=10)
        first = queue.add("sync", 0, group="disk", key="k")
        second = queue.add("sync", 0, group="disk", priority=-1)
        queue.take(0)
        for _ in range(3):
            self.assertEqual(queue.next_time(10), 60)
        self.assertEqual(queue.state(first, 10), "running")
        self.assertIsNone(queue.take(10))
        self.assertEqual(queue.add("sync", 10, key="k"), first)
        queue.done(first, 11)
        self.assertEqual(queue.next_time(11), 11)
        self.assertEqual(queue.take(11), second)


if __name__ == "__main__":
    unittest.main()
