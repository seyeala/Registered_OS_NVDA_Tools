import unittest

from parcels import Box, Item, ParcelError, Shipper, Zone, pack

SMALL = Box("small", 200, 150, 100, 100, 5000)
LARGE = Box("large", 600, 400, 400, 500, 20000)
HOME = Zone("home", ((1000, 400), (5000, 700), (20000, 1200)), 90)
FAR = Zone("far", ((1000, 900), (20000, 2500)), 250, remote=1000)


class ParcelsTest(unittest.TestCase):
    def setUp(self):
        self.shipper = Shipper([SMALL, LARGE], [HOME, FAR], fuel=10, oversize=2000)

    def test_a_small_order(self):
        quote = self.shipper.quote([Item("cup", 90, 100, 120, 300)], "home")
        self.assertEqual([p.box.name for p in quote.parcels], ["small"])
        self.assertEqual((quote.prices, quote.total), ((440,), 440))

    def test_remote_fee(self):
        self.assertEqual(self.shipper.quote([Item("cup", 90, 100, 120, 300)], "far").total, 1990)

    def test_the_large_item_goes_first(self):
        cup, crate = Item("cup", 90, 100, 120, 300), Item("crate", 390, 390, 500, 9000)
        parcels = pack([cup, crate], [SMALL, LARGE])
        self.assertEqual([p.items for p in parcels], [[crate, cup]])
        self.assertEqual(parcels[0].box, LARGE)

    def test_fragile_items_travel_apart(self):
        cup, vase = Item("cup", 90, 100, 120, 300), Item("vase", 90, 100, 130, 300, fragile=True)
        self.assertEqual([p.items for p in pack([cup, vase], [LARGE])], [[vase], [cup]])

    def test_above_the_last_band(self):
        heavy = Box("heavy", 600, 400, 400, 500, 40000)
        quote = Shipper([heavy], [HOME]).quote([Item("iron", 300, 300, 300, 21000)], "home")
        self.assertEqual(quote.total, 1380)

    def test_what_cannot_be_sent(self):
        for items, zone in (
            ([], "home"), ([Item("cup", 9, 9, 9, 9)], "moon"), ([Item("pole", 900, 9, 9, 9)], "home")
        ):
            with self.assertRaises(ParcelError):
                self.shipper.quote(items, zone)


if __name__ == "__main__":
    unittest.main()
