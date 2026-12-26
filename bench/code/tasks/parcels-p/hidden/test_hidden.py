import unittest

from parcels import Box, Item, ParcelError, Shipper, Zone, pack


def cube(name, side, weight=0, limit=100_000):
    return Box(name, side, side, side, weight, limit)


def block(sku, weight, side=100, fragile=False):
    return Item(sku, side, side, side, weight, fragile)


# One gram more costs one cent more, so that prices show the charged weight.
STEPS = Zone("steps", tuple((grams, 1000 + grams) for grams in range(1, 41)), 7)
FLAT = Zone("flat", ((100_000, 1000),), 0)


class HiddenTest(unittest.TestCase):
    def test_the_box_counts_for_the_limit(self):
        box = cube("one", 300, 200, 1000)
        a, b = block("a", 400), block("b", 400)
        self.assertEqual([p.items for p in pack([a, b], [box])], [[a, b]])
        c = block("c", 401)
        self.assertEqual([p.items for p in pack([a, c], [box])], [[c], [a]])
        with self.assertRaises(ParcelError):
            pack([block("d", 801)], [box])
        self.assertEqual(len(pack([block("e", 800)], [box])), 1)

    def test_the_last_box_can_hold_the_weight(self):
        boxes = [cube("weak", 120, 100, 1000), cube("strong", 150, 100, 3000), cube("big", 400, 100)]
        for weight, name in ((900, "weak"), (901, "strong"), (2900, "strong"), (2901, "big")):
            self.assertEqual([p.box.name for p in pack([block("a", weight)], boxes)], [name])

    def test_equal_items_keep_their_order(self):
        a, b, c, d = block("a", 5), block("b", 9), block("c", 5), block("d", 5)
        packed = pack([a, b, c, d], [Box("pair", 200, 100, 100, 0, 1000)])
        self.assertEqual([p.items for p in packed], [[b, a], [c, d]])

    def test_weight_bands(self):
        zone = Zone("home", ((1000, 400), (5000, 700)), 90)
        shipper = Shipper([cube("box", 100, 100)], [zone])
        wanted = {
            1000: 400, 1001: 700, 5000: 700, 5001: 790, 6000: 790, 6001: 880, 7000: 880, 7001: 970
        }
        for weight, cents in wanted.items():
            self.assertEqual(shipper.quote([block("a", weight - 100)], "home").total, cents)

    def test_volumetric_weight_is_rounded_up(self):
        for height, cents in ((50, 1010), (51, 1011), (55, 1011), (56, 1012)):
            shipper = Shipper([Box("flat", 100, 10, height, 1, 1000)], [STEPS])
            self.assertEqual(shipper.quote([Item("a", 5, 5, 5, 1)], "steps").total, cents)

    def test_half_a_cent_of_fuel_goes_up(self):
        for base, fuel, cents in ((250, 5, 263), (350, 5, 368), (249, 5, 261), (50, 1, 51)):
            zone = Zone("z", ((1000, base),), 0, remote=250)
            shipper = Shipper([cube("box", 100)], [zone], fuel=fuel)
            quote = shipper.quote([block("a", 5)], "z")
            self.assertEqual((quote.prices, quote.total), ((cents,), cents + 250))

    def test_the_dearest_parcel_pays_in_full(self):
        zone = Zone("z", ((200, 330), (1000, 990)), 0, remote=33)
        shipper = Shipper([cube("box", 100)], [zone], fuel=10)
        items = [block("a", 50), block("v", 500, 99), block("b", 60), block("w", 500, 98)]
        quote = shipper.quote(items, "z")
        self.assertEqual([p.items[0].sku for p in quote.parcels], ["b", "a", "v", "w"])
        # 85 percent of 330 is 280.5, of 990 841.5; the fuel comes on what is left of the price.
        self.assertEqual(quote.prices, (281 + 28, 281 + 28, 990 + 99, 842 + 84))
        self.assertEqual(quote.total, sum(quote.prices) + 33)

    def test_the_oversize_fee_is_not_reduced(self):
        long = Box("long", 1201, 100, 100, 0, 100_000)
        shipper = Shipper([long], [FLAT], fuel=10, oversize=500)
        items = [Item(sku, 1200, 100, 100, 5) for sku in "ab"]
        self.assertEqual(shipper.quote(items, "flat").prices, (1650, 1485))

    def test_cheapest_may_take_more_parcels(self):
        zone = Zone("z", ((10, 100), (1000, 900)), 0)
        shipper = Shipper([cube("large", 100, 0), cube("small", 30, 0), cube("tiny", 5)], [zone])
        items = [block("a", 1, 30), block("b", 1, 30)]
        self.assertEqual(shipper.quote(items, "z").total, 900)
        best = shipper.cheapest(items, "z")
        self.assertEqual([p.box.name for p in best.parcels], ["small", "small"])
        self.assertEqual((best.prices, best.total), ((100, 85), 185))
        self.assertEqual(shipper.quote(items, "z").total, 900)

    def test_cheapest_of_equal_quotes(self):
        def names(boxes, items, zone=FLAT):
            quote = Shipper(boxes, [zone]).cheapest(items, zone.name)
            return [p.box.name for p in quote.parcels]

        # What quote gives comes before the same total in a box with an earlier name.
        self.assertEqual(names([cube("a", 90), cube("b", 50)], [block("x", 1, 40)]), ["b"])
        # The same total: 185 for one large parcel or for two small ones.
        zone = Zone("z", ((10, 100), (1000, 185)), 0)
        boxes = [cube("small", 30), cube("tall", 100)]
        items = [block("x", 1, 30), block("y", 1, 30)]
        self.assertEqual(names(boxes, items, zone), ["tall"])
        # Here quote opens two parcels, because the largest box may not weigh much.
        light = [cube("wide", 100, limit=40), cube("firm", 60)]
        pair = [block("x", 40, 30), block("y", 40, 30)]
        zone = Zone("z", ((50, 100), (1000, 185)), 0)
        self.assertEqual(len(Shipper(light, [zone]).quote(pair, "z").parcels), 2)
        self.assertEqual(names(light, pair, zone), ["firm"])
        # Two boxes that are both better than quote's: the first by name, whatever the order given.
        zone = Zone("z", ((10, 100), (1000, 900)), 0)
        boxes = [cube("d", 30), cube("c", 31), cube("big", 100)]
        self.assertEqual(names(boxes, items, zone), ["c", "c"])

    def test_cheapest_raises_like_quote(self):
        shipper = Shipper([cube("box", 100)], [FLAT])
        for items, zone in (([], "flat"), ([block("a", 1)], "moon"), ([block("a", 1, 101)], "flat")):
            with self.assertRaises(ParcelError):
                shipper.cheapest(items, zone)

    def test_fragile_items_apart_in_cheapest(self):
        items = [block("a", 1, 40), block("v", 1, 40, fragile=True), block("b", 1, 40)]
        quote = Shipper([cube("box", 100)], [FLAT]).cheapest(items, "flat")
        self.assertEqual([[i.sku for i in p.items] for p in quote.parcels], [["a", "b"], ["v"]])
        self.assertEqual(quote.prices, (1000, 850))


if __name__ == "__main__":
    unittest.main()
