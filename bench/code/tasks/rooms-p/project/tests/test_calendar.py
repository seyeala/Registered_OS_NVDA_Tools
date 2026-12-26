import unittest

from rooms import BookingError, Calendar, Closure, Room


class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.calendar = Calendar([Room("Ash", 4), Room("Birch", 10)], [Closure(600, 660, "Ash")])

    def test_book_and_list(self):
        self.calendar.book("Ash", 100, 160)
        self.calendar.book("Ash", 60, 100)
        self.assertEqual([b.start for b in self.calendar.bookings("Ash")], [60, 100])

    def test_a_taken_room_is_refused(self):
        self.calendar.book("Ash", 100, 160)
        with self.assertRaises(BookingError):
            self.calendar.book("Ash", 159, 200)

    def test_a_closed_room_is_refused(self):
        with self.assertRaises(BookingError):
            self.calendar.book("Ash", 650, 700)
        self.calendar.book("Birch", 650, 700)

    def test_too_many_people(self):
        with self.assertRaises(BookingError):
            self.calendar.book("Ash", 0, 60, people=5)


if __name__ == "__main__":
    unittest.main()
