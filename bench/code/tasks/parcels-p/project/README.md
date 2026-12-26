# parcels

Packs orders into boxes and says what a courier takes for them. Lengths are whole millimetres,
weights whole grams, money whole cents.

## Packing

A box can hold a number of items if all of this is true:

- every item, taken alone, fits into it, turned in whatever way is best with its sides along the
  sides of the box; a side may be exactly as long as that of the box;
- the volumes of the items add up to no more than the volume of the box;
- the items and the empty box together weigh no more than the box's `limit`;
- the items are all fragile or all not fragile.

`pack(items, boxes)` returns a list of parcels, made like this:

1. The items are taken by volume, the largest first; of equal volume the heavier first; of equal
   volume and weight in the order given.
2. Each item goes into the first parcel, in the order in which they were opened, whose box can hold
   it together with what is in there. If there is none, a new parcel is opened with the largest box
   by volume that can hold the item (of equally large ones the first by name). If no box can,
   `ParcelError` is raised.
3. When all items are in, every parcel gets the smallest box by volume that can hold what is in it
   (of equally small ones the first by name).

`Parcel.items` lists the items in the order in which they were put in.

## Prices

- The volumetric weight of a parcel is the volume of its box divided by 5000 (mm³ per gram), rounded
  up. A parcel is charged by its volumetric weight or by its real weight, items and box, whichever
  is more.
- A `Zone` has `bands`: pairs `(grams, cents)`, lightest first. The base price of a parcel is that of
  the first band whose grams are not less than the charged weight. A parcel heavier than the last
  band pays the last band's price and `extra` for every started 1000 g above that band.
- A parcel is oversize if its box's longest side is over 1200 mm, or that side plus twice the sum of
  the two others is over 3000 mm. It then pays the shipper's `oversize` fee as well.
- The fuel surcharge is `fuel` percent of base price and oversize fee together, reckoned for each
  parcel and rounded to a whole cent, half a cent up.
- A parcel's price is base price, oversize fee and fuel surcharge. A shipment's total is the sum of
  its parcels' prices and, once for the shipment and without fuel surcharge, the zone's `remote` fee.

`Shipper.quote(items, zone)` packs the items and returns a `Quote` with `parcels`, their `prices` in
the same order, and the `total`. It raises `ParcelError` if there are no items, the zone does not
exist or something cannot be packed.
