Three things are wanted.

1. The courier sent parcels back because they were heavier than the box allows, although the limits
   we entered are right. And the courier's invoice is sometimes higher than our quote: mostly by a
   cent, now and then by the price of a whole weight band. Make quotes behave as README.md says.

2. The courier now gives a discount on shipments of several parcels, and `Shipper.quote` must reckon
   with it: the parcel with the highest base price pays its base price in full (if several have the
   same highest one, the first of them in the order of the parcels), every other parcel pays 85
   percent of its base price, rounded to a whole cent, half a cent up. This reduced base price then
   takes the place of the base price in all that README.md says about the price of a parcel; the
   oversize fee itself is not reduced.

3. Add a method `Shipper.cheapest(items, zone)`. It returns the cheapest of these quotes: the one
   that `quote` gives, and, for every box, the one that `quote` would give if that box were the only
   one there is. A box with which not everything can be packed is passed over. Of quotes with the
   same total it takes the one with the fewest parcels; if there are still several, the one that
   `quote` gives if it is among them, and otherwise the one for the box whose name comes first. It
   raises `ParcelError` where `quote` does.
