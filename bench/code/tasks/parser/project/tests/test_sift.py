import unittest

from sift import Query, QueryError, sift

PEOPLE = [
    {"name": "Ann", "age": 31, "city": "Oslo", "tags": ["new", "vip"]},
    {"name": "Bob", "age": 25, "city": "Rome", "tags": []},
    {"name": "Cleo", "age": 47, "city": "New York", "address": {"zip": "10001"}},
]


class SiftTest(unittest.TestCase):
    def names(self, text):
        return [person["name"] for person in sift(PEOPLE, text)]

    def test_conditions(self):
        self.assertEqual(self.names("age >= 31"), ["Ann", "Cleo"])
        self.assertEqual(self.names('city = "New York"'), ["Cleo"])
        self.assertEqual(self.names("name ~ 'O'"), ["Bob", "Cleo"])
        self.assertEqual(self.names("tags = 'vip'"), ["Ann"])
        self.assertEqual(self.names("address.zip = '10001'"), ["Cleo"])
        self.assertEqual(self.names("  "), ["Ann", "Bob", "Cleo"])

    def test_combining(self):
        self.assertEqual(self.names("age < 30 or age > 40 and city = 'Oslo'"), ["Bob"])
        self.assertEqual(self.names("(age < 30 or age > 40) and city != 'Rome'"), ["Cleo"])
        self.assertEqual(self.names("not city = 'Oslo'"), ["Bob", "Cleo"])

    def test_a_query_can_be_run_again(self):
        query = Query("age > 30")
        self.assertEqual(len(query.run(PEOPLE)), 2)
        self.assertEqual(len(query.run(PEOPLE[1:])), 1)

    def test_errors(self):
        for text, position in (("age >", 5), ("age > 3 4", 8), ("name = 'Ann", 7), ("& = 1", 0)):
            with self.assertRaises(QueryError) as caught:
                Query(text)
            self.assertEqual(caught.exception.position, position)


if __name__ == "__main__":
    unittest.main()
