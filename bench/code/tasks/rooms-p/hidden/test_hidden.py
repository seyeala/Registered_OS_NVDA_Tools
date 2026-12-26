import unittest

from rooms import BookingError, Calendar, Closure, Room


class HiddenTest(unittest.TestCase):
    def test_ids_are_never_used_again(self):
        calendar = Calendar([Room("Ash", 4)])
        first = calendar.book("Ash", 0, 10)
        second = calendar.book("Ash", 10, 20)
        calendar.cancel(first.id)
        third = calendar.book("Ash", 20, 30)
        self.assertEqual(calendar.bookings("Ash"), [second, third])
        calendar.cancel(third.id)
        self.assertNotIn(calendar.book("Ash", 40, 50).id, {first.id, second.id, third.id})

    def test_cleaning_before_the_next_booking(self):
        calendar = Calendar([Room("Ash", 4, cleaning=15)])
        calendar.book("Ash", 100, 200)
        for span in ((50, 86), (214, 220)):
            with self.assertRaises(BookingError):
                calendar.book("Ash", *span)
        calendar.book("Ash", 50, 85)
        calendar.book("Ash", 215, 220)

    def test_cleaning_may_fall_into_a_closure(self):
        calendar = Calendar([Room("Ash", 4, cleaning=15)], [Closure(100, 200)])
        calendar.book("Ash", 50, 100)
        self.assertEqual(calendar.free_slots(0, 300, 10), [("Ash", 0, 35), ("Ash", 200, 300)])

    def test_slots_of_several_rooms(self):
        calendar = Calendar([Room("Birch", 10), Room("Ash", 4)], [Closure(50, 60, "Birch")])
        calendar.book("Ash", 20, 30)
        self.assertEqual(
            calendar.free_slots(0, 100, 20),
            [("Ash", 0, 20), ("Birch", 0, 50), ("Ash", 30, 100), ("Birch", 60, 100)],
        )
        self.assertEqual(
            calendar.free_slots(0, 100, 20, people=5), [("Birch", 0, 50), ("Birch", 60, 100)]
        )

    def test_overlapping_closures(self):
        calendar = Calendar(
            [Room("Ash", 4)], [Closure(10, 90, "Ash"), Closure(20, 30), Closure(85, 95)]
        )
        self.assertEqual(calendar.free_slots(0, 100, 1), [("Ash", 0, 10), ("Ash", 95, 100)])

    def test_what_lies_outside_does_not_count(self):
        calendar = Calendar([Room("Ash", 4, cleaning=5)], [Closure(0, 50), Closure(300, 400)])
        calendar.book("Ash", 90, 110)
        calendar.book("Ash", 198, 210)
        self.assertEqual(calendar.free_slots(100, 200, 1), [("Ash", 115, 193)])
        self.assertEqual(calendar.free_slots(120, 190, 70), [("Ash", 120, 190)])
        self.assertEqual(calendar.free_slots(120, 190, 71), [])

    def test_every_slot_can_be_booked_whole(self):
        rooms = [Room("Ash", 4, cleaning=7), Room("Birch", 4)]
        closures = [Closure(40, 45), Closure(120, 130, "Birch")]
        spans = [("Ash", 10, 20), ("Ash", 60, 80), ("Birch", 0, 5), ("Birch", 90, 100)]

        def fresh():
            calendar = Calendar(rooms, closures)
            for span in spans:
                calendar.book(*span)
            return calendar

        slots = fresh().free_slots(0, 200, 3)
        self.assertEqual(len(slots), 8)
        for name, start, end in slots:
            fresh().book(name, start, end)
            for wider in ((start - 1, end), (start, end + 1)):
                if wider[0] >= 0 and wider[1] <= 200:
                    with self.assertRaises(BookingError):
                        fresh().book(name, *wider)

    def test_bad_questions(self):
        calendar = Calendar([Room("Ash", 4)])
        for question in ((0, 10, 0), (10, 9, 1)):
            with self.assertRaises(BookingError):
                calendar.free_slots(*question)
        self.assertEqual(calendar.free_slots(10, 10, 1), [])


if __name__ == "__main__":
    unittest.main()
