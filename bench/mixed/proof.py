"""Finding errors: a 40-statement season report to be checked against notes, tables and remarks."""

import random
import re
from itertools import combinations

BOATS = [
    "Grey Plover", "Marigold", "Old Fennick", "Saltmarsh Lily", "Brindle", "Kittory", "Anselma",
    "Lowen Star", "Pipistrel", "Black Samphire", "Tamsin Rose", "Cobbler", "Merrow", "Halcyon Bay",
]  # fmt: skip
HARBOURS = ["Skelvay", "Dunmorrow", "Port Ellery", "Garrowquay", "Whinhaven", "Ostrey"]
FIRST = [
    "Ansel", "Berit", "Corin", "Dorrit", "Edda", "Fenn", "Gideon", "Hesper", "Ivo", "Jorun",
    "Kester", "Lorna", "Maud", "Niall", "Odile", "Perrin", "Quill", "Runa", "Silas", "Tilda",
]  # fmt: skip
LAST = ["Corrow", "Tarbuck", "Venn", "Aldermoor", "Pask", "Oxley", "Strake", "Hallam", "Quoy"]
EVENTS = [
    "the rope auction", "the harbour inspectors' visit", "the opening of the new slipway",
    "the blessing of the boats", "the net loft supper", "the treasurer's election",
    "the arrival of the ice machine", "the children's regatta", "the long power cut",
    "the lantern supper", "the fuel barge's open day", "the rescue drill",
]  # fmt: skip
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
RANK = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth"]
UNITS = (
    "no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen"
).split()
WEEKS = range(6)
FLEET = range(8)
KINDS = ("figure", "comparison", "name", "order")

INTRO = """The Carrow Sound fishing cooperative has drawn up a report on its six-week summer \
season. The report was typed in haste and some of its statements are wrong. Sections 1 to 6 hold \
the source material, which is reliable once the notes in it are applied. Section 7 is the report.

Conventions
- Week 1 runs from Monday 2 June to Sunday 8 June, and the other five weeks follow without a \
gap, so week 6 ends on Sunday 13 July. June has 30 days.
- "N days after" means adding N to the date: three days after a Monday is a Thursday. Every \
other way of counting days from one event to another means the same difference of dates. "The week \
of" an event is the numbered week in which its day falls.
- "More than", "fewer than", "before" and "after" are strict.
- Crates "landed" are those of the landings table as put right by the clerk's notes. A boat that \
lay up in a week landed 0 crates in it, and that 0 counts as one of its weekly figures.
- A skipper's crates are those landed by whichever boat the skipper commanded, week by week.
- Boats "of" or "from" a harbour are those with that home harbour in the register, wherever they \
sold.
- Percentages are rounded to the nearest whole number, exact halves upwards. No other figure is \
rounded."""

QUESTION = """Question
A statement in section 7 is wrong if at least one thing it asserts is false according to \
sections 1 to 6, with all notes applied and the conventions above. Judge every statement on its \
own: a statement is not wrong because it leaves something out, or because another statement \
says otherwise. Which statements are wrong? Give their numbers in rising order, separated by \
commas."""


def words(n: int) -> str:
    """Spell a number below 100."""
    if n < 20:
        return UNITS[n]
    tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()[n // 10 - 2]
    return f"{tens}-{UNITS[n % 10]}" if n % 10 else tens


def cap(text: str) -> str:
    return text[0].upper() + text[1:]


def date(day: int) -> str:
    return f"{day + 2} June" if day < 29 else f"{day - 28} July"


def distinct(values) -> bool:
    values = list(values)
    return len(set(values)) == len(values)


class World:
    """The facts: `crates` is the corrected table, `raw` the printed one."""

    def __init__(self, rng: random.Random):
        self.boats = [f"the {b}" for b in rng.sample(BOATS, 8)]
        self.harbours = rng.sample(HARBOURS, 3)
        self.home = rng.sample([0, 0, 0, 1, 1, 1, 2, 2], 8)
        self.built = rng.sample(range(1961, 2012), 8)
        self.length = rng.sample(range(94, 168), 8)
        self.crew = [rng.randint(3, 7) for _ in FLEET]
        firsts = rng.sample(FIRST, 16)
        self.people = [f"{f} {n}" for f, n in zip(firsts, rng.sample(LAST * 2, 16), strict=True)]
        self._landings(rng)
        self._command(rng)
        self._money(rng)
        self._diary(rng)

    def _landings(self, rng):
        base = [rng.randint(46, 64) for _ in FLEET]
        self.crates = c = [[b + rng.randint(-18, 18) for _ in WEEKS] for b in base]
        self.order = o = rng.sample(FLEET, 8)
        self.swap, self.turn, self.shift, self.query, self.bad_week = rng.choices(range(1, 6), k=5)
        self.idle = {o[6]: rng.choice([w for w in WEEKS if w != self.query])}
        busy = self.bad_week, self.idle[o[6]]
        self.idle[o[7]] = rng.choice([w for w in WEEKS if w not in busy])
        for b, w in self.idle.items():
            c[b][w] = 0
        self.late, self.strayed, self.asked = (rng.randint(6, 14) for _ in range(3))
        self.stray = rng.choice(WEEKS)
        self.raw = r = [row[:] for row in c]
        r[o[0]][self.swap], r[o[1]][self.swap] = c[o[1]][self.swap], c[o[0]][self.swap]
        r[o[2]][self.turn] = int(str(c[o[2]][self.turn])[::-1])
        r[o[3]][self.shift] += self.late
        r[o[3]][self.shift - 1] -= self.late
        r[o[4]][self.stray] += self.strayed
        r[o[5]][self.stray] -= self.strayed
        self.spoiled = {(o[7], self.bad_week): rng.randint(5, 15)}

    def _command(self, rng):
        self.start, self.mates = self.people[:8], self.people[8:]
        self.skipper = [[p] * 6 for p in self.start]
        self.cast = q = rng.sample(FLEET, 8)
        self.handover, self.trade = rng.randint(2, 4), rng.randint(0, 5)
        self.ill = rng.randint(1, 3)
        for w in range(self.handover, 6):
            self.skipper[q[0]][w] = self.mates[q[0]]
        self.skipper[q[1]][self.trade] = self.start[q[2]]
        self.skipper[q[2]][self.trade] = self.start[q[1]]
        for w in (self.ill, self.ill + 1):
            self.skipper[q[3]][w] = self.mates[q[4]]

        self.notable = [self.start[b] for b in q[:4]] + [self.mates[q[0]], self.mates[q[4]]]

    def _money(self, rng):
        flat, self.opening, self.odd = rng.sample(range(6, 11), 3)
        self.cut, self.even = rng.randint(2, 4), self.odd + rng.choice([-2, 2, 3])
        self.later = self.opening + rng.choice([-2, -1, 2])
        self.price = [
            [flat] * 6,
            [self.opening if w < self.cut else self.later for w in WEEKS],
            [self.even if w % 2 else self.odd for w in WEEKS],
        ]
        self.fee = rng.choice([12, 15, 18, 25])
        self.mover = rng.choice(FLEET)
        self.market = [[h] * 6 for h in self.home]
        self.away = rng.choice([h for h in range(3) if h != self.home[self.mover]])
        self.market[self.mover][4:] = [self.away] * 2

    def _diary(self, rng):
        self.events = rng.sample(EVENTS, 10)
        self.day = dict(zip(self.events, rng.sample(range(42), 10), strict=True))

    def total(self, b: int, table=None) -> int:
        return sum((table or self.crates)[b])

    def week(self, w: int, table=None) -> int:
        return sum(row[w] for row in table or self.crates)

    def of_home(self, h: int, table=None) -> int:
        return sum(self.total(b, table) for b in FLEET if self.home[b] == h)

    def by(self, person: str, table=None) -> int:
        table = table or self.crates
        return sum(table[b][w] for b in FLEET for w in WEEKS if self.skipper[b][w] == person)

    def paid(self, b: int, w: int, table=None, spoiled=True, market=None) -> int:
        lost = self.spoiled.get((b, w), 0) if spoiled else 0
        place = (market or self.market)[b][w]
        return ((table or self.crates)[b][w] - lost) * self.price[place][w]

    def gross(self, b: int, **how) -> int:
        return sum(self.paid(b, w, **how) for w in WEEKS)

    def net(self, b: int, **how) -> int:
        return self.gross(b, **how) - self.fee * sum(n > 0 for n in self.crates[b])

    def sound(self) -> bool:
        """No ties where a statement ranks things, and a believable misprint."""
        c, o = self.crates, self.order
        tens, units = divmod(c[o[2]][self.turn], 10)
        cells = sorted(n for row in c for n in row if n)
        tops = [sorted((row[w] for row in c), reverse=True)[:3] for w in WEEKS]
        columns = [[f(x) for x in xs] for f, xs in (
            (self.total, FLEET), (self.net, FLEET), (self.week, WEEKS), (self.of_home, range(3)),
            (lambda b: self.total(b, self.raw), FLEET), (self.by, self.notable),
        )]  # fmt: skip
        return (
            0 < abs(tens - units) <= 3 and units > 0
            and c[o[0]][self.swap] != c[o[1]][self.swap]
            and cells[0] < cells[1] and cells[-1] > cells[-2]
            and min(n for row in self.raw for n in row if n) > 15
            and max(map(max, self.raw)) < 100
            and all(map(distinct, columns + tops))
        )  # fmt: skip


def sources(w: World, rng: random.Random) -> str:
    """Sections 1 to 6: tables, notes and remarks."""
    boats, o, q, h = w.boats, w.order, w.cast, w.harbours
    name = [b[4:] for b in boats]
    register = ["Boat | Built | Length in metres | Crew | Home harbour"]
    register += [
        f"{name[b]} | {w.built[b]} | {w.length[b] / 10:.1f} | {w.crew[b]} | {h[w.home[b]]}"
        for b in FLEET
    ]
    posts = [
        "{s} had {b}, with {m} as mate.",
        "On {b} the mate was {m} and the skipper {s}.",
        "{m} signed on as mate under {s}, skipper of {b}.",
        "{b} went out under {s}; {m} was mate.",
        "The skipper's ticket for {b} was made out to {s}, the mate's to {m}.",
        "{s} asked for {m} as mate and got both the mate and {b}.",
        "As for {b}, {m} served as mate and {s} commanded.",
        "{b}: skipper {s}, mate {m}.",
    ]
    rng.shuffle(posts)
    roster = [
        cap(t.format(s=w.start[b], b=boats[b], m=w.mates[b]))
        for t, b in zip(posts, rng.sample(FLEET, 8), strict=True)
    ]
    changes = [
        f"{w.start[q[0]]} gave up command at the end of week {w.handover} and went ashore for "
        "good. From the next morning until the season closed, the boat was commanded by the person "
        "who had been its mate.",
        f"In week {w.trade + 1}, and in that week only, {w.start[q[1]]} and {w.start[q[2]]} "
        "traded boats as skippers. The mates stayed where they were.",
        f"{w.start[q[3]]} was ill in weeks {w.ill + 1} and {w.ill + 2}. For exactly those two "
        f"weeks the mate of {boats[q[4]]} came across and commanded in {w.start[q[3]]}'s place.",
    ]
    rng.shuffle(changes)
    rows = rng.sample(FLEET, 8)
    table = ["Boat | wk 1 | wk 2 | wk 3 | wk 4 | wk 5 | wk 6"]
    table += [" | ".join([name[b], *(str(n or "-") for n in w.raw[b])]) for b in rows]
    helper = w.skipper[o[5]][w.stray]
    notes = [
        f"The week {w.swap + 1} figures of {boats[o[0]]} and {boats[o[1]]} were entered in each "
        "other's rows.",
        f"{cap(boats[o[2]])}, week {w.turn + 1}: the two digits were typed the wrong way round.",
        f"{cap(words(w.late))} of the crates shown for {boats[o[3]]} in week {w.shift + 1} had "
        "come ashore on the Sunday evening before that week began. They belong to the earlier "
        "week.",
        f"Of what the table gives {boats[o[4]]} in week {w.stray + 1}, {words(w.strayed)} crates "
        f"were really landed by the boat that {helper} commanded in that week, and must be moved "
        "to it.",
        f"A request came in to add {words(w.asked)} crates to {boats[o[6]]} for week "
        f"{w.query + 1}. The weighing slips were looked at again and bore out the table, so the "
        "request was turned down.",
        f"{cap(words(w.spoiled[o[7], w.bad_week]))} of the crates of {boats[o[7]]} in week "
        f"{w.bad_week + 1} were condemned by the buyer. They still count as landed, but nobody "
        "paid for them.",
    ]
    rng.shuffle(notes)
    money = [
        f"In {h[0]} a crate fetched {words(w.price[0][0])} crowns from the first day to the last.",
        f"{h[1]} opened at {words(w.opening)} crowns a crate and went to {words(w.later)} from "
        f"week {w.cut + 1} on.",
        f"The buyers of {h[2]} paid {words(w.odd)} crowns in weeks 1, 3 and 5 but "
        f"{words(w.even)} in weeks 2, 4 and 6.",
    ]
    rng.shuffle(money)
    money += [
        "Every boat sold all its crates of a week in its home harbour, at that week's price, with "
        f"one exception: in weeks 5 and 6 {boats[w.mover]} sold in {h[w.away]} instead.",
        "Condemned crates bring in nothing. What the buyers pay for a boat's crates is its gross "
        f"income. For each week in which it landed at least one crate, a boat owes {w.fee} crowns "
        "in berth fees, and for a week lying up it owes none. Net income is gross income less "
        "berth fees; there are no other charges.",
    ]
    return "\n\n".join([
        "1. Register of boats\n" + "\n".join(register),
        "2. Who sailed as what at the start of the season\n" + " ".join(roster),
        "3. Changes of command\n" + " ".join(changes) + " Nothing else changed among the skippers.",
        "4. Landings in crates, as first typed (a dash means that the boat lay up)\n"
        + "\n".join(table) + "\n\nThe clerk's notes on the table. No two of them touch the same "
        "figure, and all other figures are right.\n" + "\n".join(f"- {n}" for n in notes),
        "5. Money\n" + " ".join(money),
        "6. Diary remarks, in no particular order. Each event took a single day.\n"
        + diary(w, rng),
    ])  # fmt: skip


def diary(w: World, rng: random.Random) -> str:
    """Give three events a day of their own and tie the others to events already placed."""
    first, second, third, *rest = w.events
    day = w.day
    put_off = rng.randint(3, 9)
    old = day[second] - put_off
    was = f"on {date(old)}" if old >= 0 else "before the season began"
    lines = [
        f"{cap(first)} was on {date(day[first])}.",
        f"{cap(second)} should have been held {was} but was put off, and took place on "
        f"the {DAYS[day[second] % 7]} of week {day[second] // 7 + 1}. Other remarks mean the day "
        "on which it was really held.",
        f"In week {day[third] // 7 + 1}, on the {DAYS[day[third] % 7]}, came {third}.",
    ]
    after = [
        "{e} came {n} after {a}.",
        "{a} was {n} old news when {e} came round.",
        "Count {n} on from {a} and you have the day of {e}.",
        "{n} went by from {a} to {e}.",
    ]
    before = [
        "{e} came {n} before {a}.",
        "{a} followed {e} by {n}.",
        "Those who were at {e} had {n} to wait for {a}.",
        "Go back {n} from {a} to find {e}.",
    ]
    rng.shuffle(after)
    rng.shuffle(before)
    placed = [first, second, third]
    for event in rest:
        anchor = rng.choice(placed[-4:])
        gap = day[event] - day[anchor]
        forms = after if gap > 0 else before
        forms.append(text := forms.pop(0))
        span = "a day" if abs(gap) == 1 else f"{words(abs(gap))} days"
        lines.append(cap(text.format(e=event, a=anchor, n=span)))
        placed.append(event)
    rng.shuffle(lines)
    return " ".join(lines)


def claims(w: World, rng: random.Random) -> list[tuple]:
    """All statements that can be made: kind, text, slots (fact, false values) and twin group."""
    out = []
    c, raw, boats, h, day, q = w.crates, w.raw, w.boats, w.harbours, w.day, w.cast
    when = sorted(day, key=day.get)

    def add(kind, text, *slots, twin=None):
        out.append((kind, text, slots, twin))

    def ref(b):
        """Name a boat, or describe it by the register or the crew list."""
        mate = f"the boat that started the season with {w.mates[b]} as mate"
        return rng.choice([boats[b], boats[b], f"the boat built in {w.built[b]}", mate])

    def at(n):
        """Name a week by its number or by an event in it."""
        held = [f"the week of {e}" for e in when if day[e] // 7 == n]
        return rng.choice([f"week {n + 1}", *held])

    def fig(fact, *slips):
        """A figure and its false values: likely misreadings and small slips."""
        near = [fact + d for d in (-10, -2, -1, 1, 2, 10) if fact + d > 0]
        return fact, [s for s in slips if 0 < s != fact] * 2 + rng.sample(near, 2)

    def small(fact):
        return fact, [n for n in (fact - 1, fact + 1) if n >= 0]

    def rivals(items, score, printed=None):
        """Pairs (higher, lower), first those that the printed table puts the other way round."""
        printed = printed or score
        pairs = [(a, b) if score(a) > score(b) else (b, a) for a, b in combinations(items, 2)]
        return sorted(
            pairs, key=lambda p: (printed(p[0]) > printed(p[1]), score(p[0]) - score(p[1]))
        )

    def versus(a, b):
        return (a, b), [(b, a)]

    def in_raw(f):
        return lambda x: f(x, raw)

    touched = rng.sample(w.order[:6], 6)
    ranked = sorted(FLEET, key=w.total, reverse=True)
    weeks = sorted(WEEKS, key=w.week, reverse=True)
    grand = sum(map(w.total, FLEET))
    raw_grand = sum(map(sum, raw))

    # Derived figures
    b = touched[0]
    goal = (w.total(b) // 100 + 1) * 100
    add("figure", f"Over the six weeks {ref(b)} landed @1 crates in all.",
        fig(w.total(b), w.total(b, raw)), twin="total")
    add("figure", f"Had {ref(b)} brought in @1 more crates, its season would have come to "
        f"exactly {goal}.", fig(goal - w.total(b), goal - w.total(b, raw)), twin="total")
    b = touched[1]
    add("figure", f"Adding up all six weeks for {ref(b)} gives @1 crates, of which @2 fell in "
        "the second half of the season, weeks 4 to 6.", fig(w.total(b), w.total(b, raw)),
        fig(sum(c[b][3:]), sum(raw[b][3:])))
    place = rng.randrange(3)
    fleet = [b for b in FLEET if w.home[b] == place]
    add("figure", f"The {words(len(fleet))} boats of {h[place]} brought in @1 crates between them "
        "over the season.", fig(w.of_home(place), w.of_home(place, raw)))
    n = w.turn
    add("figure", f"All boats together put @1 crates on the quay in {at(n)}.",
        fig(w.week(n), w.week(n, raw)))
    n = rng.choice([w.shift, w.shift - 1])
    add("figure", f"{at(n)} saw a joint landing of @1 crates by the whole fleet.",
        fig(w.week(n), w.week(n, raw)))
    a, b = touched[2:4]
    add("figure", f"Up to the end of week 3, {boats[a]} and {boats[b]} had a joint catch of @1 "
        "crates.", fig(sum(c[a][:3] + c[b][:3]), sum(raw[a][:3] + raw[b][:3])))
    for b, text in zip(dict.fromkeys([w.order[7], w.mover, *touched]), (
        "Once the berth fees were paid, {b} was left with @1 crowns for the season.",
        "The net income of {b} over the six weeks was @1 crowns.",
        "{b} made @1 crowns net.",
    ), strict=False):
        slips = w.net(b, spoiled=False), w.net(b, table=raw), w.gross(b)
        home = w.net(b, market=[[x] * 6 for x in w.home])
        add("figure", text.format(b=ref(b)), fig(w.net(b), *slips, home))
    b = touched[5]
    add("figure", f"Before any berth fee came off, the crates of {ref(b)} had brought in @1 "
        "crowns.", fig(w.gross(b), w.gross(b, table=raw), w.net(b)))
    b = ranked[0]
    share = (200 * w.total(b) + grand) // (2 * grand)
    add("figure", f"{boats[b]} accounted for @1 per cent of all crates landed in the season.",
        small(share))
    for p, text in zip(rng.sample(w.notable, 4), (
        "Crates landed under the command of {p} came to @1 over the season.",
        "{p} can claim @1 crates as a skipper, whatever the boat.",
        "As skipper, {p} answered for @1 crates between the first day of the season and the last.",
        "Add up the weeks in which {p} was in command, and you reach @1 crates.",
    ), strict=True):
        own = [sum(c[b]) for b in FLEET if p in w.skipper[b]]
        add("figure", text.format(p=p), fig(w.by(p), w.by(p, raw), *own))
    b = w.order[3]
    add("figure", f"The gap between the best and the poorest week of {ref(b)} was @1 crates.",
        fig(max(c[b]) - min(c[b]), max(raw[b]) - min(raw[b])))
    target = (grand // 100 + 1) * 100
    add("figure", f"The fleet had hoped for {target} crates and ended @1 short of that.",
        fig(target - grand, target - raw_grand))
    berths = sum(n > 0 for row in c for n in row)
    add("figure", "Berth fees cost the eight boats @1 crowns in all.",
        (w.fee * berths, [w.fee * 48, w.fee * (berths + 1), w.fee * (berths - 1)]))
    n, limit = w.swap, rng.randint(48, 56)
    add("figure", f"The number of boats that landed more than {limit} crates in {at(n)} was "
        "@1.",
        small(sum(row[n] > limit for row in c)))
    spot = w.away
    sold = sum(w.paid(b, n) for b in FLEET for n in WEEKS if w.market[b][n] == spot)
    homely = sum(w.gross(b) for b in FLEET if w.home[b] == spot)
    add("figure", f"Buyers in {h[spot]} paid out @1 crowns for crates during the season.",
        fig(sold, homely))
    (b, n), lost = next(iter(w.spoiled.items()))
    add("figure", f"Had none of its crates been condemned, {ref(b)} would have earned @1 crowns "
        "more.",
        (lost * w.price[w.market[b][n]][n], [lost * x[n] for x in w.price] + [lost, lost * w.fee]))
    place = rng.randrange(3)
    metres = sum(w.length[b] for b in FLEET if w.home[b] == place)
    add("figure", f"Moored in one line, the boats from {h[place]} would measure @1 metres from "
        "end to end, not counting gaps.",
        (f"{metres / 10:.1f}", [f"{(metres + d) / 10:.1f}" for d in (-10, -3, 2, 10)]))

    n = sum(c[b][n] for b in FLEET for n in WEEKS if w.skipper[b][n] != w.start[b])
    m = sum(raw[b][n] for b in FLEET for n in WEEKS if w.skipper[b][n] != w.start[b])
    add("figure", "Count only the weeks in which a boat was not under the skipper it had at the "
        "start of the season: the crates landed in them come to @1.", fig(n, m))
    year = sorted(w.built)[4]
    old = [b for b in FLEET if w.built[b] < year]
    add("figure", f"The boats built before {year} landed @1 crates between them.",
        fig(sum(map(w.total, old)), sum(w.total(b, raw) for b in old)))
    big = [b for b in FLEET if w.crew[b] >= 5]
    n = rng.choice([w.stray, w.swap, w.shift])
    if big:
        add("figure", f"In {at(n)} the boats with a crew of five or more landed @1 crates in all.",
            fig(sum(c[b][n] for b in big), sum(raw[b][n] for b in big)))

    # Comparisons
    rich = [boats[b] for b in sorted(FLEET, key=w.net, reverse=True)]
    add("comparison", "The highest net income of the season was that of @1, the lowest that of @2.",
        (rich[0], [rich[1]]), (rich[-1], [rich[-2]]))
    for b in (w.mover, w.order[0]):
        best = sorted(WEEKS, key=lambda n: -w.paid(b, n))
        if w.paid(b, best[0]) > w.paid(b, best[1]):
            add("comparison", f"In crowns paid by the buyers, the best week of {ref(b)} was week "
                "@1.", (best[0] + 1, [best[1] + 1]))
    pair = rivals(FLEET, w.total, in_raw(w.total))
    for (a, b), text in zip(pair[:2], (
        "Over the season as a whole @1.1 landed more than @1.2, the margin being @2 crates.",
        "@1.2 finished the season @2 crates behind @1.1.",
    ), strict=True):
        margin = w.total(a) - w.total(b)
        add("comparison", text, versus(boats[a], boats[b]),
            fig(margin, abs(w.total(a, raw) - w.total(b, raw))))
    odd = [p for p in rivals(FLEET, w.net) if w.total(p[0]) < w.total(p[1])]
    a, b = odd[0] if odd else rivals(FLEET, w.net)[0]
    add("comparison", "In net income @1.1 did better than @1.2.", versus(boats[a], boats[b]))
    rest = [x for x in FLEET if x not in (a, b)]
    a, b = rivals(rest, w.net, lambda x: w.net(x, table=raw))[0]
    add("comparison", "@1.2 took home less money, after fees, than @1.1 did.",
        versus(boats[a], boats[b]))
    x, y, z = (n + 1 for n in weeks[:3])
    add("comparison", "For the fleet as a whole no week was better than week @1.1, and the "
        "runner-up was week @1.2.", ((x, y), [(y, x), (x, z)]))
    a, b = rivals([x for x in WEEKS if x not in weeks[:2]], w.week, in_raw(w.week))[0]
    add("comparison", "The fleet landed fewer crates in week @1.2 than in week @1.1.",
        versus(a + 1, b + 1))
    n = rng.randint(1, 6)
    add("comparison", "Ranked by crates over the season, from most to fewest, @1 comes "
        f"{RANK[n]} of the eight.",
        (boats[ranked[n]], [boats[ranked[n - 1]], boats[ranked[n + 1]]]))
    a, b = rivals(rng.sample(FLEET, 4), w.length.__getitem__)[0]
    age = "older" if w.built[a] < w.built[b] else "younger"
    add("comparison", f"Set beside {boats[b]}, {boats[a]} is the @1 boat and also the "
        "@2 one.", ("longer", ["shorter"]), (age, [{"older": "younger", "younger": "older"}[age]]))
    peak, b, n = max((c[b][n], b, n) for b in FLEET for n in WEEKS)
    second = max((c[x][y], x, y) for x in FLEET for y in WEEKS if (x, y) != (b, n))[1]
    others = [boats[second]] if second != b else [boats[x] for x in FLEET if x != b]
    add("comparison", "The largest landing by any boat in any one week was @2 crates, and it was "
        "@1 that made it.", (boats[b], others), fig(peak, max(map(max, raw))))
    a, b = rivals(range(3), w.of_home, in_raw(w.of_home))[0]
    add("comparison", "Taken together, the boats of @1.1 landed more crates than those of @1.2.",
        versus(h[a], h[b]))
    pair = rivals(w.notable, w.by, in_raw(w.by))
    for (a, b), text in zip(pair[:2], (
        "Judged by the crates landed under each of them, @1.1 had a better season as skipper than "
        "@1.2.", "Fewer crates came ashore under @1.2 than under @1.1.",
    ), strict=False):
        add("comparison", text, versus(a, b))
    b = w.order[0]
    rises = sum(c[b][n] > c[b][n - 1] for n in range(1, 6))
    add("comparison", f"The number of weeks in which {ref(b)} beat its own figure of the "
        "week before was @1.", small(rises))
    n = w.swap
    a, b = rivals(w.order[:2], lambda b: c[b][n])[0]
    add("comparison", f"In {at(n)} @1.1 brought in more than @1.2.",
        versus(boats[a], boats[b]))

    # Names
    def ask(b, n):
        wrong = {w.start[b], w.mates[b], w.start[q[2]], w.mates[q[4]]} - {w.skipper[b][n]}
        return w.skipper[b][n], sorted(wrong)

    spots = [(b, n) for b in FLEET for n in WEEKS if c[b][n]]
    rng.shuffle(spots)
    moved = [(b, n) for b, n in spots if w.skipper[b][n] != w.start[b]]
    dated = [(b, n, e) for b, n in moved for e in when if day[e] // 7 == n]
    dated += [(b, n, e) for b, n in spots for e in when if day[e] // 7 == n]
    b, n, e = dated[0]
    add("name", f"On the day of {e}, the person commanding {ref(b)} was @1.", ask(b, n),
        twin="post")
    add("name", f"In {at(n)} it was @1 who had command of {ref(b)}.", ask(b, n), twin="post")
    e = next(x for x in rng.sample(when, 10) if x != e)
    b = next(b for b in (*q[:4], *FLEET) if c[b][day[e] // 7])
    add("name", f"When {e} came round, {ref(b)} had @1 as its skipper.", ask(b, day[e] // 7))
    b, n = next(s for s in moved if s[0] in (q[0], q[3]))
    add("name", f"@1 was the skipper of {ref(b)} in {at(n)}.", ask(b, n))
    b = q[3]
    n = w.ill + 2
    add("name", f"In {at(n)} command of {ref(b)} lay with @1.", ask(b, n))
    add("name", f"The stand-in for {w.start[q[3]]} was @1, whose place at the start of the "
        "season had been aboard @2.", (w.mates[q[4]], [w.mates[q[3]], w.start[q[4]]]),
        (boats[q[4]], [boats[q[3]], boats[q[0]]]))
    b, n = rng.choice(list(w.idle.items()))
    other = next(x for x in w.idle if x != b)
    add("name", f"The boat that stayed idle in {at(n)} was @1, a boat from @2.",
        (boats[b], [boats[other]]), (h[w.home[b]], [x for x in h if x != h[w.home[b]]]))
    place = rng.randrange(2)
    long = sorted((b for b in FLEET if w.home[b] == place), key=w.length.__getitem__)
    add("name", f"No boat of {h[place]} is longer than @1.", (boats[long[-1]], [boats[long[-2]]]))
    b = q[5]
    add("name", f"At the start of the season {boats[b]}, a boat from @3, sailed with @1 as skipper "
        "and @2 as mate.", (w.start[b], [w.start[q[6]]]), (w.mates[b], [w.mates[q[7]]]),
        (h[w.home[b]], [x for x in h if x != h[w.home[b]]]))
    low, b, n = min((c[b][n], b, n) for b in FLEET for n in WEEKS if c[b][n])
    add("name", f"Leaving out weeks spent lying up, the poorest single landing was that of @1 in "
        f"week {n + 1}, with {low} crates.", (boats[b], [boats[x] for x in FLEET if x != b]))
    for n, text in zip(rng.sample([w.swap, w.stray, w.shift, w.turn], 4), (
        "The best catch of {n} was that of @1, with @2 next.",
        "In {n} two boats landed more than all the others: @1 came first and @2 second.",
    ), strict=False):
        top = [boats[b] for b in sorted(FLEET, key=lambda b: -c[b][n])]
        add("name", text.format(n=at(n)), (top[0], [top[2]]), (top[1], [top[2], top[3]]))

    # Time order
    i = rng.randint(1, 7)
    a, b = when[i], when[i + 1]
    gap = day[b] - day[a]

    def span(n, unit):
        return f"{words(n)} {unit}{'s' * (n != 1)}"

    add("order", "@1.1 was over before the day of @1.2 dawned.", versus(a, b), twin="time")
    add("order", f"{b} came @1 after {a}.", (span(gap, "day"),
        [span(x, "day") for x in (gap - 1, gap + 1, gap + 7) if x > 0]), twin="time")
    i = rng.choice([x for x in range(8) if x != i])
    add("order", "@1.2 came later than @1.1.", versus(when[i], when[i + 1]))
    trio = [when[x] for x in sorted(rng.sample(range(10), 3))]
    add("order", "Three dates in the order in which they came: @1.1, then @1.2, then @1.3.",
        (tuple(trio), [(trio[1], trio[0], trio[2]), (trio[0], trio[2], trio[1])]))
    add("order", "Of all the events in the diary the earliest was @1 and the last @2.",
        (when[0], [when[1]]), (when[-1], [when[-2]]))
    i = rng.randint(3, 7)
    add("order", f"By the day of {when[i]}, @1 of the other diary events had already taken place.",
        small(i))
    a, b = rng.sample(when[1:-1], 2)
    add("order", f"{a} fell on a @1.", (DAYS[day[a] % 7], [DAYS[(day[a] + d) % 7] for d in (1, 6)]))
    add("order", f"The date of {b} was @1, which is in week @2.",
        (date(day[b]), [date(x) for x in (day[b] - 1, day[b] + 1) if x // 7 == day[b] // 7]),
        (day[b] // 7 + 1, [x for x in (day[b] // 7, day[b] // 7 + 2) if 0 < x < 7]))
    states = "had already given up", "still had"
    late = min(when, key=lambda e: abs(day[e] - w.handover * 7))
    gone = day[late] >= w.handover * 7
    add("order", f"On the day of {late}, {w.start[q[0]]} @1 the command of {boats[q[0]]}.",
        (states[not gone], [states[gone]]))
    old = sorted(rng.sample(FLEET, 2), key=w.built.__getitem__)
    years = w.built[old[1]] - w.built[old[0]]
    add("order", "@1.1 was built @2 before @1.2.", versus(boats[old[0]], boats[old[1]]),
        (span(years, "year"),
         [span(x, "year") for x in (years - 1, years + 1, years + 10) if x > 0]))
    back = w.ill * 7 + 14
    near = [e for e in when if day[e] >= w.ill * 7]
    if near:
        e = min(near, key=lambda e: abs(day[e] - back))
        states = "was still away sick", "had returned to command"
        add("order", f"When {e} took place, {w.start[q[3]]} @1.",
            (states[day[e] >= back], [states[day[e] < back]]))
    return out


def report(pool: list[tuple], rng: random.Random, size: int = 40) -> tuple[list[str], list[int]]:
    """Pick the statements, spoil a few, and return the texts and the numbers of the wrong ones."""
    group = rng.choice(["total", "post", "time"])
    rng.shuffle(pool)
    twins = [p for p in pool if p[3] == group]
    chosen = twins + [p for p in pool if p[3] != group][: size - 2]
    # One twin is wrong and the other right, so the report contradicts itself at least once.
    spoil = [0]
    for kind in KINDS:
        if kind != twins[0][0]:
            spoil.append(rng.choice([i for i, p in enumerate(chosen) if i > 1 and p[0] == kind]))
    others = [i for i in range(2, size) if i not in spoil]
    spoil += rng.sample(others, rng.randint(1, 5))
    texts, wrong = [], []
    for number, i in enumerate(rng.sample(range(size), size), 1):
        _, text, slots, _ = chosen[i]
        facts = [fact for fact, _ in slots]
        said = facts[:]
        if i in spoil:
            k = rng.randrange(len(slots))
            said[k] = rng.choice([v for v in slots[k][1] if v != facts[k]])

        def fill(match, said=said):
            value = said[int(match[1]) - 1]
            return str(value[int(match[2]) - 1] if match[2] else value)

        texts.append(cap(re.sub(r"@(\d)(?:\.(\d))?", fill, text)))
        if said != facts:
            wrong.append(number)
    return texts, wrong


def make(seed: int) -> tuple[str, str]:
    """Return the question text and the answer for a seed."""
    rng = random.Random(seed)
    while not (world := World(rng)).sound():
        pass
    texts, wrong = report(claims(world, rng), rng)
    body = "\n".join(f"({n}) {text}" for n, text in enumerate(texts, 1))
    parts = [INTRO, sources(world, rng), "7. The report\n" + body, QUESTION]
    return "\n\n".join(parts), ", ".join(map(str, wrong))
