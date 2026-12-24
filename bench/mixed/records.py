"""Benchmark questions on one bundle of dated papers that contradict each other.

make(seed) returns (question, answer). A stated rule of evidence settles every fact: what a
kind of paper is worth, and what corrections, withdrawals and approvals do.
"""

import random

PLACES = """Arnholt Brackwey Corrisand Dunmarrow Eskerby Fennick Garrowby Hulmstrand Inverlass
Kettersey Lorne_Gill Marrabeck Netherwyke Ostrey Pellagarth Quennick Rushaven Skelder""".split()
OLD_NAMES = ["Gannet End", "Tanner's Point", "Widow's Corner", "the Salt House", "Cold Knuckle"]
PEOPLE = """Ada_Brunel Casper_Thole Dorit_Velling Emeric_Stroud Freya_Oxnard Gideon_Pask
Hester_Quayle Ivo_Lanyard Jonna_Merrick Konrad_Fisk Lioba_Hartnoll Magnus_Yarrow Nerys_Coldwell
Osric_Tamblyn Petra_Windle Rufus_Eldon""".split()
FIRMS = ["Tolliver & Marsh", "Ockenden Brothers", "Harl & Daughters", "the Brindle Works"]
DONORS = ["the Halloran Fund", "the Society of Friends of the Firth", "the Merriweather Bequest"]
SKINS = [  # organisation, place, places, item, items, three makes
    ("Skarrow Lights Trust", "light", "lights", "pane", "panes", ["clear", "ribbed", "amber"]),
    ("Morvane Jetties Trust", "jetty", "jetties", "plank", "planks", ["oak", "larch", "elm"]),
    ("Tarn Firth Halls Trust", "hall", "halls", "sash", "sashes", ["plain", "leaded", "arched"]),
]
MEETINGS = [  # what the minutes tell, how other papers refer to it
    ("The boardroom stove had failed, so the Council sat in the school library.",
     "the meeting in the school library"),
    ("The current failed twice and the last items were taken by candlelight.",
     "the meeting that ended by candlelight"),
    ("Before business a barometer was presented to the oldest of our volunteers.",
     "the meeting at which the barometer was presented"),
    ("We began forty minutes late, the chair's car having slid into a ditch.",
     "the meeting that was held up by the ditch"),
    ("Members stood in silence for a minute in memory of Otto Brandreth, a former chair.",
     "the meeting that opened with a minute's silence"),
    ("A member's dog got at the sandwiches during the first item.",
     "the meeting where the dog ate the sandwiches"),
    ("Two pupils of the town school sat in and were allowed to ring the bell.",
     "the meeting the two pupils sat in on"),
]
LETTERS = [
    ("I write this on the night train, so forgive the hand.", "on the night train"),
    ("The doctor keeps me in bed this week, and I write from there.", "from a sickbed"),
    ("I am at my sister's wedding and have stolen half an hour for this.", "at a wedding"),
    ("The office is being painted and I write this in the garden.", "in the garden"),
]

RULE = """The {org} looks after seven {places} on the two sides of a firth. This year it is
replacing worn {items}. Below are its papers on the matter, all of one year, in no particular
order. They contradict each other. The Trust settles such cases by the following rule, and so
must you.

1. Counts. For the number of {items} to be replaced at a {place}, a survey sheet beats every other
paper; next comes a handover note; then all the rest. This holds whatever the dates are.

2. Decisions. For everything the Trust decides (which {places} are in this year's programme, which
make of {item} each one gets, prices, spares, carriage, gifts), the minutes of the Council beat
every other paper; next come letters from the Director; then all the rest. Again the dates do not
matter. "All the rest" is every paper not named here: e-mails from anybody, letters from outsiders,
an auditor's note, a newspaper.

3. Between two papers of the same kind that disagree, the one with the later date wins. A paper
that is silent on a point leaves that point as it was.

4. Corrections. A correction counts as if it had stood in the corrected paper from the start: it
has the kind and the date of that paper, however and whenever it was sent, and changes only what it
names. Only the person who wrote the paper can correct it; minutes can be corrected by the
Secretary or by the Council itself at a later meeting. A "correction" by anybody else is only a
paper of its own kind and date. A new count or a new decision is not a correction.

5. Withdrawals. A paper, or a part of one, that is withdrawn by its writer (a resolution: by the
Council) counts as never written, so that whatever held without it holds again. A withdrawal can
itself be taken back, wholly or in part; the paper then counts again to that extent, with its first
date. Taking a {place} out of the programme is a new decision and not a withdrawal.

6. Proposals, offers and quotations settle nothing by themselves. If the Council approves one, then
what it approved, and no more, counts as minutes of the day of approval, in the wording the paper
had on that day, earlier corrections included. Rule 4 does not reach further: what happens to the
proposal after its approval does not change what was approved. A resolution with a condition counts
if the condition was met in time, and otherwise not at all.

7. The day that matters is 31 August. A paper dated later settles nothing, with one exception: a
correction or a withdrawal of a paper from before that day works back as in 4 and 5.

A fact that only one paper gives, and that no other disputes, is to be taken as true."""

QUESTION = """Work out what this year's programme costs as the matter stood at the end of 31
August. For each {place} in the programme on that day, add the number of spare {items} per {place}
to the number of {items} to be replaced there, multiply by the price of one {item} of the make that
the {place} gets, and add the carriage for that {place}. Add up these amounts for all the {places}
in the programme and subtract the gift. All figures are whole crowns and nothing is to be rounded.
What is the result in crowns? Give the number only."""

# Key: (heading, wordings of the paper, separated by blank lines). Each wording has the same facts.
PAPERS = {
    "m1": ("Minutes of the Council", """
{ev1} Present: {chair} in the chair; {director}, Director; {secretary}, Secretary, who kept these
minutes; {treasurer}, Treasurer; {surveyor}, Surveyor; {manager}, works manager. The replacement
of {items} was then settled. {Group1} will get {g1} {items}, {group2} will get {g2} ones, and
{group3} will get {g3} ones; this holds for each {place} whenever its turn comes. We reckon with
{p1} crowns for {a_g1} {item}, {p2} for {a_g2} one and {p3} for {a_g3} one. All of them are in this
year's programme but {F}, which must wait. Carriage is put at {k1} crowns for each {place} in the
programme. {Donor} is expected to give {d1} crowns. Members supposed that {A} would need some
{a0:w} new {items} and {C} about {c0:w}.

Those attending were {chair} (chair), {director} (Director), {treasurer} (Treasurer), {surveyor}
(Surveyor), {manager} (works manager) and, taking the minutes, {secretary} (Secretary). {ev1} On
the {items}: the Council wants {g3} ones at {group3}, {g1} ones at {group1} and {g2} ones at
{group2}, and that is to apply to a {place} no matter in which year it is done. {F} is put off; the
other six make up this year's programme. For the money it was resolved to count {p3} crowns
apiece for {g3} {items}, {p1} for {g1} and {p2} for {g2}, and to allow {k1} crowns of carriage per
{place} in the programme. The gift of {donor} was entered at {d1} crowns. Somebody from the floor
guessed at {c0:w} {items} for {C} and {a0:w} for {A}."""),
    "spring": ("Survey sheet, signed {surveyor}", """
First round of the year, dry and cold. To be replaced: at {D} {d1n}, at {G} {g1n}, at {A} {a1}. {E}
is better than I feared with {e1:w}. At {B} I make it {b1:w}, two of them already gone. {F} has
{f1}. I did not get to {C}: the track was under water, so there is no figure for it.

I went round everywhere except {C}, where a bull stood in the only gate and I turned back without
counting. {B} wants {b1} new {items}, {E} {e1}. {A} is in a poorer state: {a1:w}. For {G} put down
{g1n:w}; for {F}, {f1:w}; and for {D}, where I counted twice to be sure, {d1n:w}."""),
    "letter1": ("Letter from the Director", """
{lv1} I have been over the costs again. Carriers ask more than they did, and we shall pay {k2}
crowns for each {place}, wherever it is. I also want {s3:w} spare {items} left at every {place}, so
that we need not send a boat for a single {item}. Please work with these figures from now on.

{lv1} Two things for the budget. Every {place} is to be sent {s3:w} {items} more than it needs, to
be kept as spares. And reckon carriage at {k2} crowns a {place}; the old amount will not do."""),
    "m2": ("Minutes of the Council", """
{ev2} Spares: each {place} in the programme is to receive {s1:w} {items} over and above those to be
replaced, at the same price as the others there. {X} is taken out of this year's programme because
of the quarrel about its access road. {F} is taken into the programme on one condition: the
written consent of the Estate, on whose ground it stands, must be in the Secretary's hands by the
end of 30 June.

The road to {X} is in dispute, and it was resolved to strike {X} from this year's programme. {ev2}
As {F} stands on ground of the Estate, it was agreed that it joins the programme provided that the
Secretary holds the Estate's consent, in writing, no later than 30 June, that day included. The
number of spare {items} was set at {s1:w} for every {place} in the programme, to be paid for like
the rest of what that {place} gets."""),
    "offer": ("Letter from {donor}", """
Dear Council, we have read about your work with pleasure and can do one of two things. If a brass
plaque with our name goes up at every {place}, we shall give {dp} crowns. If you would rather not
have plaques, we shall give {dn} crowns and ask for nothing. Do let us know which you prefer.

Our trustees met last night. They would give you {dn} crowns with no strings attached. Some of them
are fond of brass, however, and with a plaque of ours at each {place} the sum would be {dp} crowns.
The choice is yours, and we shall not be offended either way."""),
    "proposal": ("Letter from the Director", """
{lv2} I should like the Council to think again about the makes. What we chose for {D} will not last
there, and I propose {gD2} {items} for it. I propose the same sort of change at {C}, which would be
better off with {gC2} ones. I leave both to the Council.

{lv2} May I put two proposals to the next meeting? The first is that {C} should get {gC2} {items}
in place of those we had in mind. The second is that {D} should get {gD2} ones. The rest can stay as
it is."""),
    "news": ("Cutting from the Firth Courier", """
The gale of {gale} June took slates off half the town and put the ferry on the sand. The {org} was
spared the worst, though a reader tells us that {B} alone has lost more than {b2:w} {items}. "We
are counting," said {surveyor}, who was seen up a ladder.

Three days after the gale of {gale} June the firth is still sweeping up. No one was hurt. At {B}, we
hear, {b9} {items} are gone; the {org} would not confirm it, and its Surveyor, {surveyor}, asked us
kindly to get off the ladder."""),
    "storm": ("Survey sheet, signed {surveyor}", """
Second round, made because of the gale; I went only where people had reported damage. {B}: now
{b2:w}. {Old}: {e2}, among them some I had passed as sound. {F}: {fx:w} more than I found at {D}
on my first round. The other {places} I have not been to again.

After the gale I looked again at three of the {places}. {Old} has gone up to {e2:w}. {B} has {b2}
to be replaced. As for {F}, take what I had for {D} on the first round and add {fx:w}; that is what
{F} needs now. Nothing new about the others."""),
    "m3": ("Minutes of the Council", """
{ev3} The letter that the Director wrote {lr2} was read out. What it proposes for {D} was approved;
what it proposes for {C} was not. {G} is taken out of this year's programme, as the ground beneath
it has been found unsafe. Of the two offers made by {donor} the Council accepted {plaque}.

{donor_cap} has left us a choice, and by five votes to two we took {plaque}. The ground under {G} is
giving way, and nothing will be done there this year: it was resolved to take {G} out of the
programme. {ev3} From the letter written {lr2} by the Director the Council adopted the part about
{D}. The part about {C} found no majority."""),
    "quote": ("Letter from {firm}", """
We thank you for your enquiry and quote as follows, each {item} finished and packed: {g2}, {q2}
crowns; {g3}, {q3} crowns; {g1}, {q1} crowns. We should be glad to have your decision in the course
of July. {seller}, for the firm.

Having seen your samples we can make {g1} {items} at {q1} crowns each, {g3} ones at {q3} and {g2}
ones at {q2}. Carriage is not our affair. We hold these prices until the end of the year.
{seller}, for the firm."""),
    "requote": ("Letter from {firm}", """
A slip of the pen in our quotation, for which I alone am to blame: {a_g2} {item} costs {q2x} crowns
and not what I wrote. The other two prices were right. With apologies, {seller}.

When I wrote out our quotation I looked at the wrong line of the book. Please correct the price of
the {g2} {items} to {q2x} crowns each; nothing else changes. Yours, {seller}."""),
    "retract": ("E-mail from {surveyor} to {secretary}", """
Please throw away the sheet I made after the gale. I was tired, it was getting dark, and I no
longer trust a line of it. I withdraw it entirely.

I have slept badly over my second sheet, the one from the week of the gale. I think I mixed up my
notes. Consider the whole of it withdrawn, please."""),
    "consent": ("Letter from the Estate", """
We have no objection to the work at {F} and hereby give our consent. The gate must be kept shut
because of the sheep.

Consent is given to the {org} for the replacing of {items} at {F}, which stands on our ground. We
would ask your people to stay off the lower meadow until the hay is in."""),
    "arrival": ("E-mail from {secretary} to {director}", """
You asked about the paper from the Estate. It has come: the postman gave it to me himself on
{arrived}. I had heard nothing from them before that, in writing or otherwise. It is in the green
folder.

For your files: the only thing I ever had from the Estate is their letter about {F}. I took it out
of our box on {arrived}, the day it was delivered. The date at the head of it is their own, not
mine."""),
    "m4": ("Minutes of the Council", """
The figures of {firm} were on the table. For {g2} and {g3} {items} their prices were approved; for
{g1} ones the Council stays with what it had resolved before. {ev4} The road has been settled, and
the resolution about {X} passed at {ref2} is withdrawn. For {places} on the north side the carriage
will be {k3} crowns each; on the south side it stays as it is.

It costs more to get things across the water: for each of the {places} on the north side carriage
is raised to {k3} crowns, with no change for the south side. {ev4} The Council withdrew what it had
resolved about {X} at {ref2}, the neighbours having made peace. The quotation of {firm} was
approved for two makes, the {g3} and the {g2}. It was not approved for the {g1} {items}, whose price
remains as the Council set it."""),
    "restore": ("E-mail from {surveyor} to {secretary}", """
I found my notebook, and the sheet I asked you to throw away was sound after all, except for one
line: at {B} I had counted the shed next door as well. So I take back my withdrawal, but not for
{B}. What I wrote about the rest is good.

You will think me a weathercock. The sheet I withdrew should stand again, as I have checked it
against photographs. Only the entry for {B} stays withdrawn; the photographs show that I counted a
good many {items} there twice."""),
    "handover": ("Handover note, written by {manager} for {newcomer}", """
Welcome, {newcomer}. You take over as works manager on Monday, so here is what is in my head. On the
north side you have {north_said}; all the others are on the south side. At {C} I counted myself, and
{c1:w} {items} are to be replaced. At {D} it is {d2n:w}. Our Surveyor calls {E} by its old name,
{old}, when the mood takes hold, and you will find it so on some of the sheets. The key to the store
hangs behind the clock.

To {newcomer}, my successor. Do not trust the ferry on Sundays. {E} was once called {old}, and the
Surveyor still writes that now and then; it is one and the same {place}. My own counts of what is to
be replaced: {d2n} at {D}, {c1} at {C}. You will need to know which {places} lie on the north side:
they are {north_said}, and no others. The rest lie to the south."""),
    "fix_c_own": ("E-mail from {manager} to {newcomer}", """
Retired for a week and already writing to you. In what I left you there is a wrong number for {C}.
It should say {c2:w}. The rest I would sign again.

I looked at my old pocket diary last night. For {C} I had counted {c2} {items}, not the number I
gave you in my note. Would you change it there? My regards to everybody."""),
    "fix_c_other": ("E-mail from {treasurer} to {newcomer}", """
There is a wrong number for {C} in the note your predecessor left you. It should say {c2:w}. Please
regard this as a correction of the note.

A correction to the note you were given when you started: for {C} it must be {c2} {items}. I had
this from the boatman, who is usually right. Would you change it there?"""),
    "late_make": ("Letter from the Director", """
{lv3} I must correct the letter I wrote {lr2}. Where I spoke of {D}, I meant {gD3} {items}; I
simply put down the wrong word. I am sorry that nobody noticed, myself least of all.

{lv3} Reading through my copies I see a mistake in the letter written {lr2}. For {D} it ought to
have said {gD3} {items}. Please correct it accordingly."""),
    "fix_m1": ("E-mail from {secretary} to {newcomer}", """
A correction to my minutes of {ref1}. I have compared them with my shorthand: the price resolved
that evening for {a_g1} {item} was {p1x} crowns, and I typed something else. The other prices are
as they should be.

Since you ask about prices: my own minutes of {ref1} have a typing error, corrected herewith:
for {g1} {items} the Council had resolved on {p1x} crowns each. I am glad you made me look."""),
    "postcard": ("Postcard from {manager} to {newcomer}", """
Sea air at last. It came to me on the pier that I sent you to the wrong shore: {N} is on the south
side. Please strike it from the northern ones in my note.

Greetings from the seaside. One thing in the note I left you must be put right. Of the {places} that
I listed as northern, {N} does not belong there; it lies to the south."""),
    "raise": ("Letter from {firm}", """
We regret to say that our own costs have risen. From now on we must ask {q3x} crowns for each {g3}
{item}. We trust that you will understand. {seller}, for the firm.

Please note our new price of {q3x} crowns for {a_g3} {item}, which replaces the one we gave you
earlier in the summer. {seller}, for the firm."""),
    "m_aug_D": ("Minutes of the Council", """
{ev6} The fitters having spoken against it, the Council withdrew the one change of make that it
had approved at {ref3}. The Treasurer reported on the bank account.

The Treasurer's report on the account was heard. {ev6} There was one change of make among the
resolutions of {ref3}. The Council withdraws that resolution, after advice from the fitters."""),
    "m_aug_price": ("Minutes of the Council", """
{ev6} Members were displeased that {firm} should ask more for one make so soon after the price had
been agreed. The Council withdrew its approval of the quotation as far as that make is concerned.
For the other make the approval stands.

The Treasurer's report on the account was heard. The Council approved two prices of {firm} at
{ref4}, and the firm has since tried to raise one of them. The approval of that one is withdrawn;
the other is left alone. {ev6}"""),
    "m_aug_G": ("Minutes of the Council", """
{ev6} An engineer has looked at the ground that was thought unsafe and finds nothing wrong with it.
The Council therefore withdrew what it had resolved on that account at {ref3}.

The Treasurer's report on the account was heard. The fear about the ground, which had led to a
resolution at {ref3}, turns out baseless, and the Council withdraws that resolution. {ev6}"""),
    "fix_a_own": ("E-mail from {surveyor} to {newcomer}", """
I copied a number wrongly on my first sheet of the year. At {A} there were {a2:w} {items} to be
replaced that day, not what is written. My fault, and please put it right on the sheet.

About {A}: my notebook for the first round says {a2}, and the sheet says something else. The
notebook is right. Take this as a correction of the sheet, for {A} only."""),
    "fix_a_other": ("E-mail from {newcomer} to {surveyor}", """
A number was copied wrongly on your first sheet of the year. At {A} there must have been {a2:w}
{items} to be replaced that day, not what is written. I am putting it right in my own papers and
take it that you agree.

About {A}: the caretaker's diary says {a2} for the day of your first round, and your sheet says
something else. I believe the diary. Take this as a correction of the sheet, for {A} only."""),
    "manager": ("E-mail from {newcomer} to {treasurer}", """
Now that I have settled in: I was at {A} yesterday and counted {a3:w} {items} that must go. For the
{g1} ones I am using the {q1} crowns that {firm} quoted, since the Council approved the quotation in
July.

Two figures for your budget. {A} needs {a3} new {items}; I walked round it with the caretaker this
week. And the price of {a_g1} {item} is {q1} crowns, according to the quotation of {firm}, which I
understand has been approved."""),
    "audit": ("Note by the auditor, {auditor}", """
I have looked through the Trust's papers on the {items} and find as follows. {D} requires {d3n:w}.
{E} should be taken at {e1}, since the later sheet was withdrawn. The gift to be set against the
cost is {d1} crowns, as in the first minutes of the year. {G} I treat as part of the programme.

My findings, for what they are worth to the Council: the income from {donor} is {d1} crowns; the
{items} to be replaced are {d3n} at {D} and, the Surveyor having withdrawn the second sheet, {e1:w}
at {E}; and I see no reason to leave {G} out of the programme."""),
    "letter3": ("Letter from the Director", """
{lv4} So that there is no doubt about the programme: {Y} is no longer in it, for we have too few
hands. {G}, on the other hand, will be done this year after all. {f_wrong}

{lv4} People keep asking me what is in the programme and what is not. {f_wrong} {G} is in, whatever
you may have heard. {Y} I have taken out, because the fitters cannot be everywhere."""),
    "autumn": ("Survey sheet, signed {surveyor}", """
Third round, in fine weather. I had time for two of the {places} only. At {D} there are now {d4n:w}
to be replaced, and at {A} {a4:w}.

Went out again to see how things stand now. {A}: {a4}. {D}: {d4n}. The rest must wait for my knee to
get better."""),
    "m5_fix": ("Minutes of the Council", """
{ev5} {Y} is taken out of this year's programme, there being too few hands. It was then pointed
out that the minutes of {ref2} give a wrong number of spares. What was resolved there was {s2:w}
spare {items} for each {place}, and the Council corrects those minutes accordingly.

The Council resolved to drop {Y} from this year's programme. {ev5} The number of spare {items} per
{place} in the minutes of {ref2} was found to be a mishearing. Several members remembered the vote,
and the entry is corrected to {s2:w}."""),
    "m5_new": ("Minutes of the Council", """
{ev5} {Y} is taken out of this year's programme, there being too few hands. It was then said that
the number of spares fixed at {ref2} has proved wrong in practice. The Council resolved that each
{place} is to have {s2:w} spare {items} instead.

The Council resolved to drop {Y} from this year's programme. {ev5} The number of spare {items} per
{place} chosen at {ref2} was thought unwise after the summer. By a show of hands it was changed to
{s2:w}."""),
}

ONES = """zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen""".split()
TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
MONTHS = "- - - March April May June July August September".split()


class Num(int):
    """An integer that a wording can show in digits, or in words with the format ":w"."""

    def __format__(self, spec: str) -> str:
        if spec != "w":
            return f"{int(self):,}"
        ten, one = divmod(self, 10)
        return ONES[self] if self < 20 else TENS[ten] + (f"-{ONES[one]}" if one else "")


def _join(names: list[str]) -> str:
    return ", ".join(names[:-1]) + " and " + names[-1]


def _article(word: str) -> str:
    return ("an " if word[0] in "aeo" else "a ") + word


def _cap(text: str) -> str:
    return text[0].upper() + text[1:]


def _facts(rng: random.Random) -> dict:
    """Draw everything the papers say, true or not, and the switches that decide what counts."""
    f = {k: rng.random() < 0.5 for k in ("in_time", "early", "own_a", "own_c", "fix_m2", "brass")}
    f["name"] = dict(zip("ABCDEFG", rng.sample(PLACES, 7), strict=True))
    makes = [1, 1, 2, 2, 3, 3, rng.randint(1, 3)]
    rng.shuffle(makes)
    f["make"] = dict(zip("ABCDEFG", makes, strict=True))
    f["new_d"], f["late_d"] = rng.sample([m for m in (1, 2, 3) if m != f["make"]["D"]], 2)
    f["new_c"] = rng.choice([m for m in (1, 2, 3) if m != f["make"]["C"]])
    f["X"], f["Y"] = rng.sample("ABCDE", 2)
    f["undone"] = rng.choice(["D", "price", "G"])  # what the Council withdraws in August
    f["N"], *others = rng.sample("ABCDE", 5)
    f["north"] = [*others[:2], *rng.sample("FG", rng.randint(0, 2))]
    for keys, low, high in (
        ("a0 a1 a2 a3 a4", 14, 58), ("b1 b2", 14, 44), ("c0 c1 c2", 14, 58),
        ("d1n d2n d3n d4n", 14, 48), ("e1 e2", 14, 58), ("g1n", 14, 58), ("fx", 4, 11),
        ("s1 s2 s3", 2, 7), ("k1 k2 k3", 110, 390), ("p1 p1x p2 p3 q1 q2 q2x q3", 31, 89),
    ):
        keys = keys.split()
        f.update(zip(keys, map(Num, rng.sample(range(low, high + 1), len(keys))), strict=True))
    # The gale did harm, carriage rises, and only one price of the firm (q3) ever goes up.
    for low, high in (("b1", "b2"), ("e1", "e2"), ("k1", "k2"), ("k1", "k3"), ("q2x", "q2")):
        f[low], f[high] = sorted((f[low], f[high]))
    f["f1"] = Num(f["d1n"] + f["fx"] - rng.randint(1, 3))
    f["q3x"] = Num(f["q3"] + rng.randint(3, 12))
    f["gale"] = Num(rng.randint(2, 4))
    f["b9"] = Num(f["b2"] + rng.randint(2, 9))
    f["d1"], f["dn"], f["dp"] = (Num(10 * n) for n in sorted(rng.sample(range(90, 290), 3)))
    return f


def _answer(f: dict) -> int:
    """Apply the rule to the facts."""
    count = {
        "A": f["a2"] if f["own_a"] else f["a1"],
        "B": f["b1"],
        "C": f["c2"] if f["own_c"] else f["c1"],
        "D": f["d1n"],
        "E": f["e2"],
        "F": f["d1n"] + f["fx"],
    }
    if not f["in_time"]:
        del count["F"]
    if f["undone"] == "G":
        count["G"] = f["g1n"]
    make = f["make"] | ({} if f["undone"] == "D" else {"D": f["new_d"]})
    price = {
        1: f["p1x"],
        2: f["q2x"] if f["early"] else f["q2"],
        3: f["p3"] if f["undone"] == "price" else f["q3"],
    }
    spares = f["s2"] if f["fix_m2"] else f["s1"]
    cost = sum(
        (n + spares) * price[make[p]] + (f["k3"] if p in f["north"] else f["k1"])
        for p, n in count.items()
    )
    return cost - (f["dp"] if f["brass"] else f["dn"])


def _words(f: dict, rng: random.Random) -> dict:
    """Everything a wording can name: facts, people, events."""
    org, place, places, item, items, makes = rng.choice(SKINS)
    makes = dict(enumerate(rng.sample(makes, 3), 1))
    name = {k: v.replace("_", " ") for k, v in f["name"].items()}
    w = {k: v for k, v in f.items() if isinstance(v, Num)} | name
    w |= {"org": org, "place": place, "places": places, "item": item, "items": items}
    w |= {"X": name[f["X"]], "Y": name[f["Y"]], "N": name[f["N"]]}
    w["north_said"] = _join(sorted(name[p] for p in [*f["north"], f["N"]]))
    for m, make in makes.items():
        group = [name[p] for p in rng.sample("ABCDEFG", 7) if f["make"][p] == m]
        w |= {f"g{m}": make, f"a_g{m}": _article(make), f"group{m}": _join(group)}
    w |= {"Group1": w["group1"], "gD2": makes[f["new_d"]], "gD3": makes[f["late_d"]]}
    w["gC2"] = makes[f["new_c"]]
    roles = "chair director secretary treasurer surveyor manager newcomer seller auditor".split()
    people = [p.replace("_", " ") for p in rng.sample(PEOPLE, len(roles))]
    w |= dict(zip(roles, people, strict=True))
    for i, (told, ref) in enumerate(rng.sample(MEETINGS, 6), 1):
        w |= {f"ev{i}": told, f"ref{i}": ref}
    for i, (told, ref) in enumerate(rng.sample(LETTERS, 4), 1):
        w |= {f"lv{i}": told, f"lr{i}": ref}
    w |= {"firm": rng.choice(FIRMS), "donor": rng.choice(DONORS), "old": rng.choice(OLD_NAMES)}
    w |= {"Donor": _cap(w["donor"]), "donor_cap": _cap(w["donor"]), "Old": _cap(w["old"])}
    w["plaque"] = "the one with the plaques" if f["brass"] else "the one without plaques"
    w["arrived"] = rng.choice(["28 June", "29 June"] if f["in_time"] else ["2 July", "3 July"])
    w["f_wrong"] = name["F"] + (
        " is not in it and will have its turn another year." if f["in_time"]
        else " is in it, as I have told the people there."
    )
    return w


def _dates(f: dict, rng: random.Random) -> dict[str, tuple[int, int]]:
    """The papers of this bundle with (month, day), each drawn from its own span of days."""
    after_gale = f["gale"] + 3
    spans = {
        "m1": (3, 8, 16), "spring": (4, 8, 18), "letter1": (4, 21, 28), "m2": (5, 5, 11),
        "offer": (5, 13, 19), "proposal": (5, 21, 28), "news": (6, after_gale, after_gale),
        "storm": (6, 8, 11), "m3": (6, 13, 17), "quote": (6, 18, 21), "retract": (6, 22, 25),
        "consent": (6, 25, 27), "arrival": (7, 4, 5), "m4": (7, 10, 13), "restore": (7, 14, 18),
        "requote": (7, 6, 8) if f["early"] else (7, 15, 18), "handover": (7, 19, 22),
        "late_make": (7, 23, 28), "fix_c_own" if f["own_c"] else "fix_c_other": (7, 29, 31),
        "fix_m1": (8, 1, 3), "postcard": (8, 3, 7), "raise": (8, 4, 7),
        f"m_aug_{f['undone']}": (8, 9, 12),
        "fix_a_own" if f["own_a"] else "fix_a_other": (8, 10, 14), "manager": (8, 16, 19),
        "audit": (8, 20, 24), "letter3": (8, 26, 29), "autumn": (9, 4, 9),
        "m5_fix" if f["fix_m2"] else "m5_new": (9, 12, 18),
    }
    return {k: (month, rng.randint(low, high)) for k, (month, low, high) in spans.items()}


def make(seed: int) -> tuple[str, str]:
    """Return the question text and its answer for a seed."""
    rng = random.Random(seed)
    facts = _facts(rng)
    words = _words(facts, rng)
    papers = []
    for key, (month, day) in _dates(facts, rng).items():
        head, wordings = PAPERS[key]
        body = rng.choice(wordings.strip().split("\n\n"))
        papers.append(f"[{_cap(head)}, {day} {MONTHS[month]}]\n{' '.join(body.split())}")
    rng.shuffle(papers)
    rule = "\n\n".join(" ".join(part.split()) for part in RULE.split("\n\n"))
    parts = [rule, "THE PAPERS", *papers, "THE QUESTION", " ".join(QUESTION.split())]
    return "\n\n".join(parts).format_map(words), str(_answer(facts))
