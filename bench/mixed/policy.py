"""Rules applied to cases: a ferry compensation code and 25 claims told in prose.

Every case is a hand-written story whose numbers, dates and boats are drawn from the seed; it
returns its text with the facts (Trip) from which award() computes the answer.
"""

import random
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import NamedTuple

CASES = 25
RIDERS = 9  # cases that get a second fact
CHANGE = date(2023, 7, 1)
ISLES = ["Skerrin", "Hallow Isle", "Little Vane", "Brae Holm"]
BOATS = [
    ("Milk Boat", 410, "Carrowmouth", "Skerrin"),
    ("Early Packet", 495, "Hallow Isle", "Dunsel"),
    ("Market Boat", 580, "Skerrin", "Carrowmouth"),
    ("Heron", 665, "Dunsel", "Little Vane"),
    ("Noon Mail", 750, "Carrowmouth", "Brae Holm"),
    ("School Boat", 860, "Little Vane", "Dunsel"),
    ("Tide Runner", 960, "Dunsel", "Hallow Isle"),
    ("Grey Goose", 1055, "Brae Holm", "Carrowmouth"),
    ("Evening Packet", 1150, "Hallow Isle", "Carrowmouth"),
    ("Lantern Boat", 1290, "Carrowmouth", "Little Vane"),
]
WOMEN = (
    "Ilva Maren Tessaly Oda Brisa Wenna Corrie Sunniva Pell Jorun Annis Thea Marit Elspa Liv "
    "Nerys Dagny Rowena Hesper Una Ketura Sorrel Ysolde Greta Mirren Blythe Ragna Isolde"
).split()
MEN = (
    "Corin Aldo Tavish Bram Osk Leif Piran Edrik Joss Hamo Ruark Stellan Wilf Anders Dov "
    "Torquil Gethin Magnus Ivo Rafe Sten Lorcan Emrys Kester Odo Fenn Halvar Silas"
).split()
SURNAMES = (
    "Trenn Oskarby Vellacott Marrable Drumlin Haskett Quoyle Pendry Sorley Thwaite Brannock "
    "Keld Ormsay Lathbury Fenwright Skeld Corvane Dunmore Yarrick Tolliver Gansey Whelk Marl "
    "Ruddock Averill Stroma Culver Penhale Inskip Boddam Harrack Lusk Tregear Voe Mossman "
    "Eldritch Farrow Garth Hobday Jessop Kirrin Mundy Norrey Pascoe Quill Ravel Sark Tamsin "
    "Usher Wray Yelland Zeal Bessemer Cragg Dorling Eskdale"
).split()
HOURS = "twelve one two three four five six seven eight nine ten eleven".split()
PAST = {0: "", 5: "five past ", 10: "ten past ", 15: "a quarter past ", 20: "twenty past ",
        25: "twenty-five past ", 30: "half past "}
TO = {35: "twenty-five to ", 40: "twenty to ", 45: "a quarter to ", 50: "ten to ", 55: "five to "}
NUMBERS = "no one two three four five six seven eight nine ten eleven twelve".split()
EDGES = [44, 45, 46, 52, 57, 59, 60, 61, 119, 120, 121, 179, 180, 181, 239, 240, 241, 359, 360]


class Person(NamedTuple):
    full: str
    first: str
    last: str


class Boat(NamedTuple):
    name: str
    dep: int
    due: int
    start: str
    end: str
    fare: int


class Order(NamedTuple):
    port: str
    day: date
    start: int
    end: int


@dataclass(frozen=True)
class Trip:
    """The facts of one passenger on one sailing."""

    boat: Boat
    day: date
    delay: int
    child: bool = False
    islander: bool = False
    ticket: str = "single"  # or "season", "scholar"
    patient: bool = False
    declined: bool = False
    notice: int = 0  # minutes of correct warning from the Company before departure
    staff: bool = False  # employed by the Company and not paying the full Fare
    gate: int = 60  # minutes before departure
    fed: bool = False  # a free hot meal the passenger could eat
    voucher: int = 0
    received: date | None = None
    discharged: date | None = None  # in hospital from the sailing until this day
    proxy: bool = False
    repeat: bool = False


def award(t: Trip, orders: list[Order]) -> int:
    new = t.day >= CHANGE
    if t.repeat or t.gate < 10:
        return 0
    if t.received:
        last = t.day + timedelta(21 if t.received >= CHANGE else 28)
        if t.discharged and t.discharged > last and not t.proxy:
            last = t.discharged + timedelta(14)
        if t.received > last:
            return 0
    closed = any(
        o.day == t.day and o.port in (t.boat.start, t.boat.end) and o.start <= t.boat.dep <= o.end
        for o in orders
    )
    saved = t.patient and (new or not t.declined)
    basic = 0
    if not (closed and not saved or t.notice >= 2880 or t.staff):
        fare = 40 if t.ticket != "single" else t.boat.fare // (2 if t.child else 1)
        quarters = 4 if t.delay >= 240 else 2 if t.delay >= 120 else t.delay >= (45 if new else 60)
        sixths = 3 if t.islander and t.ticket != "season" else 2
        basic, rest = divmod(fare * quarters * sixths, 8)
        assert not rest
        if t.delay < 360:
            basic = min(basic, 150)
    meal = (18 if new else 12) if t.delay >= 180 and not t.fed else 0
    total = max(basic + meal - t.voucher, 0)
    return total if total >= 10 or t.child else 0


def hhmm(minute: int) -> str:
    return f"{minute // 60 % 24:02}:{minute % 60:02}"


def dm(day: date) -> str:
    return f"{day.day} {day:%B}"


def upper(clause: str) -> str:
    return clause[0].upper() + clause[1:]


class Desk:
    """Draws the boats, orders, people and dates that the stories use."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.boats = [
            Boat(n, dep := base + 5 * rng.randint(-4, 4), dep + 5 * rng.randint(11, 32), a, b,
                 16 * rng.randint(4, 11))
            for n, base, a, b in BOATS
        ]
        self.women, self.men, self.surnames = (
            rng.sample(pool, len(pool)) for pool in (WOMEN, MEN, SURNAMES)
        )
        # 30 June is kept for midnight and return_leg
        self.used = {(b.name, date(2023, 6, 30)) for b in self.boats}
        self.draw_orders()

    def draw_orders(self) -> None:
        """Four closures; each has one covered boat, and some have a near miss after or before."""
        rng = self.rng
        while True:
            days = rng.sample([date(2023, 6, d) for d in range(3, 27)], 2)
            days += rng.sample([date(2023, 7, d) for d in range(5, 32)], 2)
            self.orders, self.covered, self.after, self.before = [], [], [], []
            for day in days:
                boat = rng.choice(self.boats[1:8])
                order = Order(rng.choice([boat.start, boat.end]), day,
                              boat.dep - 5 * rng.randint(4, 30), boat.due + 5 * rng.randint(9, 45))
                self.orders.append(order)
                self.covered.append((boat, order))
                for b in self.boats:
                    if order.port in (b.start, b.end) and b.dep > order.end:
                        self.after.append((b, order))
                    if order.port == b.end and b.dep < order.start and b.due > order.start:
                        self.before.append((b, order))
            if self.after and self.before and max(o.end for o in self.orders) < 1380:
                break
        self.orders.sort(key=lambda o: o.day)
        for pool in (self.covered, self.after, self.before):
            rng.shuffle(pool)

    def woman(self) -> Person:
        return self.person(self.women.pop())

    def man(self) -> Person:
        return self.person(self.men.pop())

    def person(self, first: str) -> Person:
        last = self.surnames.pop()
        return Person(f"{first} {last}", first, last)

    def trip(self, *spans: tuple[int, int], new: bool | None = None, boat: Boat | None = None,
             days: tuple[int, int] | None = None, **facts) -> Trip:
        """A sailing nobody else has used, on a day without closures; the delay is in a span.

        days counts from the amendment; new only says on which side of it the sailing is.
        """
        rng = self.rng
        lo, hi = rng.choice(spans or ((44, 62), (90, 250)))
        edges = [e for e in EDGES if lo <= e <= hi]
        delay = rng.choice(edges) if edges and rng.random() < 0.5 else rng.randint(lo, hi)
        new = rng.random() < 0.5 if new is None else new
        first, last = days or ((0, 45) if new else (-40, -1))
        while True:
            b = boat or rng.choice(self.boats)
            day = CHANGE + timedelta(rng.randint(first, last))
            if (b.name, day) not in self.used and all(o.day != day for o in self.orders):
                self.used.add((b.name, day))
                return Trip(b, day, delay, **facts)

    def on(self, day: date) -> str:
        """A date, sometimes as a weekday counted within its month."""
        nth = (day.day - 1) // 7
        if nth > 3 or self.rng.random() < 0.6:
            return dm(day)
        return f"the {['first', 'second', 'third', 'fourth'][nth]} {day:%A} in {day:%B}"

    def boat(self, t: Trip) -> str:
        b = t.boat
        return self.rng.choice([
            f"the {b.name}", f"the {b.name}", f"the {hhmm(b.dep)} out of {b.start}",
            f"the {hhmm(b.dep)} to {b.end}", f"the boat that leaves {b.start} at {hhmm(b.dep)}",
        ])

    def clock(self, minute: int) -> str:
        """A time of day, sometimes in words; past midnight it names the next morning."""
        hour, rest = minute // 60 % 24, minute % 60
        if minute >= 1440:
            return f"{hhmm(minute)} the next morning"
        if rest % 5 or hour in (0, 11, 23) or self.rng.random() < 0.4:
            return hhmm(minute)
        part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
        return f"{PAST[rest] if rest <= 30 else TO[rest]}{HOURS[(hour + (rest > 30)) % 12]}" + (
            " o'clock" if not rest else "") + f" in the {part}"

    def span(self, minutes: int) -> str:
        hours, rest = divmod(minutes, 60)
        if minutes <= 130 and self.rng.random() < 0.5 or not hours:
            return f"{minutes} minutes"
        text = f"{hours} hour{'s' * (hours > 1)}"
        return text + (f" and {rest} minute{'s' * (rest > 1)}" if rest else "")

    def ashore(self, t: Trip) -> str:
        """A clause that gives the moment of the gangway, as a time or against the timetable."""
        at, late = self.clock(t.boat.due + t.delay), self.span(t.delay)
        return self.rng.choice([
            f"the gangway went down at {at}",
            f"it was {at} before the gangway was lowered at {t.boat.end}",
            f"nobody could step ashore until the gangway was lowered at {at}",
            f"the purser's log has the gangway down at {at}",
            f"the gangway at {t.boat.end} was lowered at {at}",
            f"the gangway was lowered {late} after the timetabled arrival",
            f"the boat had her gangway down {late} later than the timetable promises",
        ])

    def after_closure(self, boat: Boat, order: Order, **facts) -> Trip:
        crossing = boat.due - boat.dep if order.port == boat.start else 0
        self.used.add((boat.name, order.day))
        landed = order.end + crossing + self.rng.randint(4, 40)
        return Trip(boat, order.day, landed - boat.due, **facts)


# The stories. Each returns a list of (text, trips); almost all have a single entry.


def jammed(d):
    p, wait = d.woman(), d.rng.randint(9, 24)
    t = d.trip((45, 68), (120, 135), (240, 255))
    tied = d.clock(t.boat.due + t.delay - wait)
    return [(f"{p.full} was bringing two crates of seedlings over on {d.boat(t)} on {d.on(t.day)}. "
             f"By her own watch the ropes were made fast at {tied}, but the gangway had jammed in "
             f"its cradle and it was another {wait} minutes before it could be lowered and "
             "anybody got off. The seedlings survived.", [t])]


def birthday(d):
    p, t = d.woman(), d.trip((60, 119), (120, 175), (240, 300))
    child, shift = d.rng.choice(d.women[:9]), d.rng.choice([-2, 0, 1, 1, 3])
    party = t.day + timedelta(shift)
    return [(f"The trip on {d.on(t.day)} was a treat for {p.first} {p.last}'s daughter {child}, "
             f"who {'turned' if shift <= 0 else 'was to turn'} twelve on {dm(party)}. Mother and "
             f"daughter took {d.boat(t)}; a seized pump kept everyone waiting and {d.ashore(t)}. "
             f"{p.first} claims for the two of them.", [t, replace(t, child=shift > 0)])]


def weekday_flat(d):
    p, isle = d.man(), d.rng.choice(ISLES)
    t = d.trip((60, 119), (120, 250), islander=True)
    return [(f"{p.full} teaches in Dunsel and rents a room there from Monday to Thursday, but his "
             f"house, his wife and his vote are on {isle}, and it is there that he has his main "
             f"home. On {d.on(t.day)} he sailed on {d.boat(t)}. The steering gear failed and "
             f"{d.ashore(t)}. He had marked a whole set of essays by then.", [t])]


def cottage(d):
    p, isle, t = d.woman(), d.rng.choice(ISLES), d.trip((60, 119), (120, 250))
    return [(f"{p.full} was born on {isle}, still owns her grandparents' cottage there and spends "
             "every August in it. For the rest of the year she lives in Carrowmouth, where she "
             f"runs a chandlery. Her claim concerns {d.on(t.day)} and {d.boat(t)}: a fouled "
             f"propeller, a long wait, and {d.ashore(t)}.", [t])]


def season(d):
    p, isle = d.man(), d.rng.choice(ISLES)
    t = d.trip((120, 260), islander=True, ticket="season")
    return [(f"Nobody knows the boats better than {p.full}, a joiner who has lived on {isle} all "
             "his life and crosses on an ordinary season ticket nearly every working day. "
             f"One of the bad days was {d.on(t.day)}. He was on {d.boat(t)} and {d.ashore(t)}, "
             "which cost him half a day's pay.", [t])]


def scholar(d):
    p, isle = d.woman(), d.rng.choice(ISLES)
    t = d.trip((45, 119), (120, 260), islander=True, ticket="scholar")
    return [(f"{p.full}, seventeen, lives with her parents on {isle} and goes to the college in "
             f"Dunsel on a Scholar's season ticket. She was on {d.boat(t)} on {d.on(t.day)}, a day "
             f"without lectures as it happens, when the engine overheated; {d.ashore(t)}.", [t])]


def own_treatment(d):
    p, (boat, order) = d.man(), d.covered.pop()
    t = d.after_closure(boat, order, patient=True, declined=d.rng.random() < 0.6)
    offer = (
        f"The day before, the Company had rung to offer {p.first} a free place on an earlier "
        "boat, and he had said no because he dislikes early starts."
        if t.declined else
        f"The Company had no earlier boat to offer him, though {p.first} did ask."
    )
    return [(f"{p.full} has his blood cleaned at a hospital three times a week, and it was for "
             f"one of these sessions that he was booked on {d.boat(t)} on {d.on(t.day)}. {offer} "
             f"The harbourmaster's closure held everything up that day, and {d.ashore(t)}.", [t])]


def companion(d):
    p, q, (boat, order) = d.woman(), d.man(), d.covered.pop()
    t = d.after_closure(boat, order)
    return [(f"On {d.on(t.day)} {p.first} {p.last} was on her way home from hospital, where "
             f"she had had an operation on her wrist. Her neighbour {q.full}, who is in excellent "
             f"health, had come along to carry her bag. They were booked on {d.boat(t)}, which "
             f"could not run to time because of the harbourmaster's closure that day; "
             f"{d.ashore(t)}. The two claims arrived in one envelope.",
             [replace(t, patient=True), t])]


def closed_plain(d):
    p, (boat, order) = d.woman(), d.covered.pop()
    t = d.after_closure(boat, order, islander=True)
    return [(f"{p.full} keeps bees on {d.rng.choice(ISLES)}, her home these thirty years. She "
             f"had a ticket for {d.boat(t)} on {d.on(t.day)}, the day of the gale. When the "
             f"harbourmaster at last allowed traffic again the crossing was completed, and "
             f"{d.ashore(t)}. All she was given in the meantime was a glass of water.", [t])]


def closed_earlier(d):
    p, (boat, order) = d.man(), d.after.pop()
    d.used.add((boat.name, order.day))
    t = replace(d.trip((60, 119), (120, 230), boat=boat), day=order.day)
    return [(f"{p.full} is a piano tuner. On {d.on(t.day)} he took {d.boat(t)}. The staff told him "
             f"to blame the weather, since the harbourmaster had shut {order.port} for part of "
             f"that day and the boats were still out of position. Whatever the reason, "
             f"{d.ashore(t)}, and his customer had gone out.", [t])]


def closed_later(d):
    p, (boat, order) = d.woman(), d.before.pop()
    t = d.after_closure(boat, order)
    return [(f"{p.full} left {boat.start} on {d.on(t.day)} on {d.boat(t)}, on time and in fair "
             f"weather. The wind got up behind her. With {boat.end} shut by the harbourmaster, "
             "the skipper had to stand off and wait until he was let in, and "
             f"{d.ashore(t)}. She was seasick twice.", [t])]


def text_message(d):
    p, off = d.woman(), d.rng.choice([-65, -25, -10, 10, 25, 65])
    t = d.trip((120, 260), notice=2880 + off)
    sent = t.day - timedelta(2)
    return [(f"The Company's text to {p.full} was correct in every detail: {d.boat(t)} on "
             f"{d.on(t.day)} would run hours late because of a lock repair. It was sent at "
             f"{hhmm(t.boat.dep - off)} on {dm(sent)}. She read it only on the quay, being a "
             f"person who leaves her phone in a drawer. In the event {d.ashore(t)}.", [t])]


def hearsay(d):
    p, t = d.man(), d.trip((120, 230))
    return [(f"A cousin who drinks with one of the engineers had told {p.full} a good week "
             f"beforehand that {d.boat(t)} would be in trouble on {d.on(t.day)}, and the island "
             "newspaper hinted at the same. The Company itself said nothing to him. He went "
             f"anyway, with a thick novel, and {d.ashore(t)}.", [t])]


def wrong_warning(d):
    p, t = d.woman(), d.trip((120, 175), (240, 280))
    wrong, sent = t.day + timedelta(d.rng.choice([-1, 1])), t.day - timedelta(6)
    return [(f"\"You did warn me,\" writes {p.full}, \"but about the wrong day.\" She encloses "
             f"the Company's letter of {dm(sent)}, which speaks of a delay to her boat on "
             f"{dm(wrong)}. No correction followed. She travelled on {d.on(t.day)}, the day on her "
             f"ticket, on {d.boat(t)}, and that was the crossing that ran late: {d.ashore(t)}.",
             [t])]


def staff_pass(d):
    p, t = d.man(), d.trip((120, 178), (180, 300), staff=True)
    return [(f"{p.full} has worked in the Company's ticket office for eleven years. On his day "
             f"off, {d.on(t.day)}, he used his free staff pass to go fishing and picked "
             f"{d.boat(t)}. A generator failed, and {d.ashore(t)}. He caught nothing.", [t])]


def staff_paying(d):
    p, t = d.woman(), d.trip((60, 119), (120, 175), (240, 300))
    return [(f"The passes for employees were all taken on {d.on(t.day)}, so {p.full}, a deckhand "
             f"with the Company, bought a ticket for {d.boat(t)} at the window like anyone else, "
             f"at the full Fare, to get to her sister's wedding. {upper(d.ashore(t))}. She "
             "missed the vows and made the cake.", [t])]


def contractor(d):
    p, q, isle = d.man(), d.woman(), d.rng.choice(ISLES)
    t = d.trip((60, 119), (120, 175), (240, 300))
    return [(f"Two people claim for {d.boat(t)} on {d.on(t.day)}. {p.full} was a skipper with the "
             f"Company until he retired three years ago to his only home, a croft on {isle}. "
             f"{q.full}, from Dunsel, cooks in the ship's galley but is employed by a catering "
             "firm, and was travelling as a passenger that day. A rope had wrapped itself round "
             f"the shaft, and {d.ashore(t)}.", [replace(t, islander=True), t])]


def gate(d):
    p, early = d.man(), d.rng.choice([6, 8, 9, 10, 12])
    t = d.trip((120, 300), gate=early)
    return [(f"{p.full} came running up to the gate at {hhmm(t.boat.dep - early)} on "
             f"{d.on(t.day)} for {d.boat(t)}. He need not have hurried, because the boat was still "
             f"without a crew. They let him aboard with everybody else, and {d.ashore(t)}. He "
             "had been up since four.", [t])]


def coeliac(d):
    p, q, t = d.woman(), d.man(), d.trip((180, 236), (240, 330))
    return [(f"While {d.boat(t)} waited for a spare part on {d.on(t.day)}, the Company gave every "
             "passenger a free plate of hot beef pie. "
             f"{p.full} had two helpings. Her colleague {q.full} is under doctor's orders to eat "
             "no gluten, the pie was all pastry and nothing else hot was to be had, so he went "
             f"without. {upper(d.ashore(t))}. Both have claimed.",
             [replace(t, fed=True), t])]


def snacks(d):
    p, t = d.man(), d.trip((172, 190), (180, 235))
    return [(f"{p.full} wants to be fair to the crew of {d.boat(t)}. On {d.on(t.day)} they came "
             "round with free cheese sandwiches, apples and as much tea as he could drink, and "
             f"one of them played the accordion. Still, {d.ashore(t)}, and the kitchen stayed "
             "shut the whole time.", [t])]


def spent_voucher(d):
    p, t, face = d.woman(), d.trip((120, 260)), d.rng.randint(11, 29)
    same = d.rng.random() < 0.6
    why = (
        f"On the quay that day she had been handed a voucher for {face} crowns to make up for it, "
        "and she still has it at home, unspent, behind the clock."
        if same else
        f"She mentions that in April the Company gave her a voucher for {face} crowns after a "
        "different breakdown, and that she has long since spent it."
    )
    return [(f"{p.full} restores church organs and was travelling with a box of pipes on "
             f"{d.boat(t)} on {d.on(t.day)}. A gearbox gave out and {d.ashore(t)}. {why}",
             [replace(t, voucher=face * same)])]


def returned_voucher(d):
    p, q, t, face = d.man(), d.woman(), d.trip((120, 260)), d.rng.randint(12, 31)
    return [(f"{p.full} and {q.full}, partners in a small bakery, both sat through the failure of "
             f"{d.boat(t)} on {d.on(t.day)}, when {d.ashore(t)}. As a gesture the purser gave each "
             f"of them a voucher for {face} crowns. {p.first} sent his back with the claim form, "
             f"unused; {q.first} had already bought gloves in the ship's shop with hers.",
             [t, replace(t, voucher=face)])]


def posted(d):
    p, lag = d.man(), d.rng.choice([20, 21, 22, 24, 27, 28, 29])
    t = d.trip((120, 260), days=(-28, 12))
    got, sent = t.day + timedelta(lag), t.day + timedelta(lag - 4)
    return [(f"{p.full}, a slow correspondent by his own account, dated his letter {dm(sent)}; "
             f"the Company received it on {dm(got)}. It is about {d.boat(t)} on {d.on(t.day)}. An "
             f"oil leak had to be dealt with first, and {d.ashore(t)}. He had been going to look "
             "at a second-hand tractor.", [replace(t, received=got)])]


def ward(d):
    p, t = d.woman(), d.trip((120, 260))
    out = t.day + timedelta(d.rng.randint(31, 45))
    got = out + timedelta(d.rng.choice([6, 12, 13, 14, 15, 16]))
    return [(f"{p.full} fell on the harbour steps an hour after leaving {d.boat(t)} on "
             f"{d.on(t.day)}. The fall was not the Company's fault, but the crossing is another "
             f"matter, as {d.ashore(t)}. She lay in hospital without a break until she was "
             f"discharged on {dm(out)}. She then filled in the form herself, and it was received "
             f"on {dm(got)}.", [replace(t, received=got, discharged=out)])]


def ward_proxy(d):
    p, son, t = d.man(), d.rng.choice(d.men[:9]), d.trip((120, 260))
    out, lag = t.day + timedelta(d.rng.randint(36, 50)), d.rng.choice([19, 33, 34, 35])
    got = t.day + timedelta(lag)
    return [(f"The claim for {p.full} was made by his son {son}, on his behalf, and received on "
             f"{dm(got)}. {p.first} had been taken into hospital the night after his journey of "
             f"{d.on(t.day)} and did not come out until {dm(out)}. He had been on {d.boat(t)}, "
             f"where a hatch would not close, and {d.ashore(t)}.",
             [replace(t, received=got, discharged=out, proxy=True)])]


def replaced(d):
    p, t = d.woman(), d.trip((90, 125), (150, 238))
    at = d.clock(t.boat.due + t.delay)
    return [(f"\"Cancelled\" was the only word on the board when {p.full} came down to the quay "
             f"on {d.on(t.day)} for {d.boat(t)}. The Company put her and her cello on an extra "
             f"boat instead, which lowered its gangway at {t.boat.end} at {at}. She rather "
             "preferred it.", [t])]


def not_carried(d):
    p, t = d.man(), d.trip((240, 240), islander=d.rng.random() < 0.5)
    home = d.rng.choice(ISLES) if t.islander else "Carrowmouth"
    end = d.rng.choice([
        f"A friend with a crab boat took him over, and he was in {t.boat.end} barely an hour later "
        "than planned",
        "He gave the journey up, went back to where he was staying and slept",
    ])
    return [(f"The Company cancelled {d.boat(t)} on {d.on(t.day)} an hour before it should have "
             f"left. {p.full}, a stonemason whose one and only home is in {home}, was offered "
             f"nothing in its place. {end}.", [t])]


def return_leg(d):
    p, t = d.man(), d.trip((46, 58), new=False)
    home = d.trip((46, 58), new=True, boat=d.rng.choice(d.boats[1:3]))
    t = replace(t, boat=d.boats[0 if home.boat.start == "Skerrin" else 6], day=date(2023, 6, 30))
    return [(f"{p.full} went out on {d.boat(t)} on {d.on(t.day)} and {d.ashore(t)}. He stayed with "
             f"friends and came back on {d.on(home.day)} on {d.boat(home)}; this time "
             f"{d.ashore(home)}. He claims for both crossings and praises the scones.",
             [t, home])]


def family(d):
    p, t = d.woman(), d.trip((60, 119), (120, 175), boat=min(d.boats, key=lambda b: b.fare))
    a, b = d.rng.sample(d.men[:9], 2)
    old = d.rng.choice([12, 13])
    kid = replace(t, child=True)
    return [(f"{p.full} sailed with her husband and their sons {a}, {old}, and {b}, seven, on "
             f"{d.boat(t)} on {d.on(t.day)}. It was a school holiday and the boat was full. "
             f"Someone had mislaid the ignition key, of all things, and {d.ashore(t)}. {b} got a "
             "colouring book. All four are included in the claim.", [t, t, t, kid])]


def small_sum(d):
    p, t = d.man(), d.trip((120, 175), (240, 260))
    left = d.rng.choice([6, 8, 9, 10, 11, 13])
    t = replace(t, voucher=award(t, d.orders) - left)
    return [(f"When {d.boat(t)} broke down on {d.on(t.day)}, the purser went round with vouchers. "
             f"{p.full}, a retired surveyor, got one for {t.voucher} crowns and spent it the "
             f"next day on a good dinner ashore. He has checked the hour, he says, and "
             f"{d.ashore(t)}.", [t])]


def very_late(d):
    p, isle = d.woman(), d.rng.choice(ISLES)
    t = d.trip((352, 366), islander=True, boat=max(d.boats[:7], key=lambda b: b.fare))
    return [(f"What {p.full} remembers of {d.on(t.day)} is the silence after both engines stopped. "
             f"She was on {d.boat(t)}, going about her business as the vet of {isle}, where she "
             f"lives all the year round. A tug was sent for, the tow was slow, and {d.ashore(t)}. "
             "No food of any kind was served.", [t])]


def promise(d):
    p, t = d.man(), d.trip((44, 62), (100, 175))
    back = d.rng.choice([True, False])
    moved, isle = t.day + timedelta(-9 if back else 6), d.rng.choice(ISLES)
    return [(f"\"Double for everyone!\" the mate of {d.boat(t)} shouted on {d.on(t.day)}, and "
             f"{p.full} would like to hold him to it. {p.first} gave up his house in Dunsel and "
             f"moved for good to {isle} on {dm(moved)}, "
             f"{'nine days before' if back else 'six days after'} the crossing in question. As "
             f"to the crossing, {d.ashore(t)}.", [replace(t, islander=back)])]


def choir(d):
    n, k = d.rng.randint(7, 11), d.rng.randint(2, 4)
    p, isle, t = d.woman(), d.rng.choice(ISLES), d.trip((60, 119), (120, 235))
    local = replace(t, islander=True)
    return [(f"The Company received a single letter from {p.full}, who conducts a choir. "
             f"{NUMBERS[n].capitalize()} people travelled, herself included, all of them adults, "
             f"on {d.boat(t)} on {d.on(t.day)}. {NUMBERS[k].capitalize()} of the party live on "
             f"{isle} all year; the rest, {p.first} among them, come from Carrowmouth. They "
             f"rehearsed on deck during the wait, and {d.ashore(t)}. She claims for the whole "
             "party.", [local] * k + [t] * (n - k))]


def midnight(d):
    p, boat = d.man(), d.boats[9]
    t = Trip(boat, date(2023, 6, 30), d.rng.randint(1445 - boat.dep, 1445 - boat.dep + 45))
    left = hhmm(boat.dep + t.delay)
    return [(f"{p.full} had his ticket for the {boat.name} of 30 June. The relief crew had been "
             f"sent to the wrong port, and so it was already 1 July, {left} to be exact, when the "
             "boat finally pulled out. The crossing itself took precisely as long as the "
             "timetable allows, and the gangway was lowered at once. He watched the sun come up "
             "from a bench.", [t])]


def bargain(d):
    p, t, paid = d.woman(), d.trip((60, 119), (120, 175), (240, 290)), d.rng.randint(21, 39)
    return [(f"Thanks to a spring promotion {p.full} had paid only {paid} crowns for her seat on "
             f"{d.boat(t)} on {d.on(t.day)}, plus 14 for her bicycle and 9 for a deckchair. "
             f"She lists all three sums. The deckchair collapsed. A fuel line had to be replaced "
             f"on the way, and {d.ashore(t)}.", [t])]


def made_up(d):
    p, t, gain = d.man(), d.trip((44, 62), (112, 124), (232, 243)), d.rng.randint(6, 17)
    return [(f"By the harbour clock {d.boat(t)} cast off {d.span(t.delay + gain)} behind time on "
             f"{d.on(t.day)}, but with the tide under her she won back {gain} minutes on the way, "
             f"and the gangway was lowered the moment she arrived. {p.full}, who collects such "
             "figures, was on board and claims with these.", [t])]


def twins(d):
    p, t = d.woman(), d.trip((60, 119), (120, 175), (240, 280))
    a, b, isle = *d.rng.sample(d.women[:9], 2), d.rng.choice(ISLES)
    kid = replace(t, child=True, islander=True)
    return [(f"{p.full} of Dunsel was taking her granddaughters {a} and {b}, twins of nine, on an "
             f"outing on {d.on(t.day)}. The girls live with their father on {isle}. The three of "
             f"them had seats on {d.boat(t)}. A swan on the slipway began it, a flat battery did "
             f"the rest, and {d.ashore(t)}. The claim is for all three.", [t, kid, kid])]


def second_letter(d):
    """Two cases about one woman: the second repeats the first or concerns a new crossing."""
    p, t = d.woman(), d.trip((120, 260))
    first = (f"{p.full} sells lace at fairs. She was on {d.boat(t)} on {d.on(t.day)} with her "
             f"whole stock when the bilge alarm went, and {d.ashore(t)}. She was perfectly polite "
             "about it.", [t])
    if d.rng.random() < 0.6:
        hour = "in the morning" if t.boat.dep < 720 else "after midday"
        return [first, (
            f"The lace seller {p.last}, whom we have met above, wrote a second time a few days "
            f"after her first claim. She again describes her crossing of {d.on(t.day)}, on the "
            f"boat that left {t.boat.start} for {t.boat.end} {hour}, adds that her stock got damp, "
            "and asks to be paid for it.", [replace(t, repeat=True)])]
    u = d.trip((120, 260), new=t.day >= CHANGE)
    return [first, (
        f"The lace seller {p.last}, whom we have met above, sent in another form. This one is "
        f"about {d.boat(u)} on {d.on(u.day)}. The rudder had to be freed by a diver, and "
        f"{d.ashore(u)}. She is thinking of selling online.", [u])]


STORIES = [
    jammed, birthday, weekday_flat, cottage, season, scholar, own_treatment, companion,
    closed_plain, closed_earlier, closed_later, text_message, hearsay, wrong_warning, staff_pass,
    staff_paying, contractor, gate, coeliac, snacks, spent_voucher, returned_voucher, posted, ward,
    ward_proxy, replaced, not_carried, return_leg, family, small_sum, very_late, promise, choir,
    midnight, bargain, made_up, twins,
]  # fmt: skip
NO_STAMP = {own_treatment, posted, ward, ward_proxy, return_leg}
NO_FOOD = {closed_plain, coeliac, snacks, not_carried, very_late}


def rider(d: Desk, story, text: str, trips: list[Trip]) -> tuple[str, list[Trip]]:
    """Add a second fact to a case: food during the wait or the day the claim was received."""
    if story not in NO_FOOD and trips[0].delay >= 170 and d.rng.random() < 0.6:
        free = d.rng.random() < 0.65
        line = d.rng.choice([
            "During the wait the Company ladled out hot fish stew to every passenger, free of "
            "charge, and everybody ate it.",
            "A hot meal at the Company's expense was served to everyone while they waited, "
            "and eaten.",
        ] if free else [
            "A kiosk sold hot soup to those who waited, at three crowns a bowl.",
            "The Company's steward handed out free ice cream while they waited.",
        ])
        return f"{text} {line}", [replace(t, fed=free) for t in trips]
    if story in NO_STAMP:
        return text, trips
    got = trips[0].day + timedelta(d.rng.choice([18, 20, 21, 22, 23, 26, 28, 29]))
    line = d.rng.choice([
        f"The Company's stamp of receipt on the claim says {dm(got)}.",
        f"The claim was posted on {dm(got - timedelta(3))} and received on {dm(got)}.",
        f"It was {dm(got)} when the Company received the claim.",
    ])
    return f"{text} {line}", [replace(t, received=got) for t in trips]


CODE = """\
Orvane Ferries ("the Company") pays passengers for late boats under the Code below. After the \
Code come the timetable, the list of harbour closures and {n} cases. All dates are in 2023, all \
money is in crowns and all times are local, on the 24-hour clock unless put in words.

THE CODE

1. Words. (a) "Delay" is the number of minutes from the timetabled arrival to the moment the \
gangway is lowered at the destination. (b) If a sailing is cancelled and the Company carries the \
passenger to the destination on another of its boats, Delay runs from the timetabled arrival of \
the cancelled sailing to the lowering of the other boat's gangway. If the Company does not carry \
the passenger, Delay is taken to be exactly 240 minutes for every purpose of this Code, whatever \
the passenger does instead. (c) An "Islander" is a person whose main home, on the day of sailing, \
is on Skerrin, Hallow Isle, Little Vane or Brae Holm. (d) The "Fare" is the figure in the \
timetable, whatever was in fact paid; for a child who has not reached the twelfth birthday on the \
day of sailing it is half that figure, and for the holder of any kind of season ticket it is 40.
2. Basic award. For a Delay of at least 60 but less than 120 minutes the Basic award is a quarter \
of the Fare; for at least 120 but less than 240 minutes, half the Fare; for 240 minutes or more, \
the whole Fare. For a shorter Delay there is none.
3. Islanders. An Islander's Basic award is increased by half of itself. This does not apply to \
holders of a season ticket, except that it does apply to holders of a Scholar's season ticket.
4. Closed harbours. (a) There is no Basic award if, at the timetabled departure time, a closure \
listed below was in force at either port of the crossing. (b) Paragraph (a) does not apply to a \
passenger travelling to or from hospital treatment of his or her own. (c) Paragraph (b) does not \
help a passenger who had turned down a free place on an earlier boat offered by the Company.
5. Warnings. There is no Basic award if the Company itself warned the passenger of the delay or \
cancellation at least 48 hours before the timetabled departure. A message counts from when it was \
sent, not when it was read. A warning that gave the wrong day or the wrong boat does not count \
unless the Company corrected it, also at least 48 hours before.
6. Staff. A person employed by the Company on the day of sailing gets no Basic award, unless he or \
she had paid the full Fare for the ticket.
7. Ceiling. The Basic award, including any increase under clause 3, is limited to 150 for each \
passenger and sailing. There is no limit if the Delay was 360 minutes or more.
8. Meals. A passenger, child or not, whose Delay was 180 minutes or more also gets a full meal \
allowance of 12, even \
if clause 4, 5 or 6 takes away the Basic award. It is not due if the Company gave the passenger a \
free hot meal during the wait (cold food and drinks of any kind are not a hot meal), but it is \
due after all if a medical diet kept the passenger from eating that meal.
9. The gate. A passenger who reaches the gate less than 10 minutes before the timetabled departure \
gets nothing at all under this Code, even if the boat leaves late.
10. Vouchers. The face value of any voucher the Company gave the passenger on account of the same \
sailing, spent or not, is taken off the sum of Basic award and meal allowance, but never below \
zero. A voucher sent back unused with the claim is not taken off.
11. Time limit. A claim received by the Company later than the 28th day after the day of sailing \
gets nothing (the day after the sailing is the 1st day). If the passenger was in hospital on the \
last day so allowed, the claim is in time if received no later than the 14th day after the day of \
discharge. That extension is not open where someone else claims on the passenger's behalf.
12. Small sums. If what remains for a passenger and sailing after clause 10 is less than 10, \
nothing is paid. This clause does not apply to children under twelve on the day of sailing.
13. Several passengers or sailings. Each passenger and each sailing is worked out separately, even \
if they share one claim. A second claim for the same passenger and the same sailing gets nothing.
14. Promises. Nothing said by the crew or other staff adds to what this Code gives.
15. Amendment of 1 July. For sailings with a timetabled departure on or after 1 July: in clause 2, \
"60" becomes "45"; in clause 8, the allowance becomes 18; and clause 4(c) is deleted. In clause \
11, "28th" becomes "21st" for every claim received on or after 1 July, whatever the day of \
sailing. Everything else stays as it was.
"""

NOTES = """\
HOW TO READ THE CASES

The Company accepts every fact stated in a case. Where a case is silent on a point, nothing \
special applied: the passenger was twelve or older, was not an Islander, held an ordinary single \
ticket, reached the gate in good time, was not employed by the Company, was not travelling for \
hospital treatment, got no warning, voucher or hot meal from the Company, and claimed in time. \
The rules always give whole crowns, so nothing needs to be rounded. "The next morning" is \
the morning after the day of sailing, and the days of the week are those of the real 2023.
"""


def make(seed: int) -> tuple[str, str]:
    """The question text and its answer."""
    rng = random.Random(seed)
    desk = Desk(rng)
    told = [second_letter(desk)]
    for i, story in enumerate(rng.sample(STORIES, CASES - 2)):
        [(prose, trips)] = story(desk)
        told.append([rider(desk, story, prose, trips) if i < RIDERS else (prose, trips)])
    slots = rng.sample(range(CASES), CASES)
    cases = {}
    for story in told:
        mine = sorted(slots.pop() for _ in story)
        cases.update(zip(mine, story, strict=True))
    prose = "\n\n".join(f"Case {i + 1}. {cases[i][0]}" for i in range(CASES))
    total = sum(award(t, desk.orders) for i in range(CASES) for t in cases[i][1])
    table = "\n".join(
        f"{b.name} | {b.start} | {hhmm(b.dep)} | {b.end} | {hhmm(b.due)} | {b.fare}"
        for b in desk.boats
    )
    closures = "\n".join(
        f"{o.port}, {dm(o.day)}, from {hhmm(o.start)} to {hhmm(o.end)}" for o in desk.orders
    )
    text = (
        f"{CODE.format(n=CASES)}\n"
        "TIMETABLE (every day; an arrival after midnight is on the next day)\n\n"
        f"Boat | From | Departs | To | Arrives | Fare\n{table}\n\n"
        f"HARBOUR CLOSURES (ordered by the harbourmaster)\n\n{closures}\n\n"
        f"{NOTES}\nTHE CASES\n\n{prose}\n\n"
        f"What is the total amount, in crowns, that the Company has to pay under the Code for all "
        f"{CASES} cases together? Give only the number."
    )
    return text, str(total)
