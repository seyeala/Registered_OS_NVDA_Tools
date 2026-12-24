"""Write the web and code task sets: tasks_web.yaml (20 questions) and tasks_pilot.yaml (7, some of
other kinds). Needs the network, not a key:

    uv run python bench/web/make_web_tasks.py CACHE_DIR

Every answer is computed from an official data feed, and checked against a second one where the
comments say so. All facts are about the past, so the answers should not change; downloads are kept
in CACHE_DIR."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from datetime import date
from fractions import Fraction
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_tasks import pattern  # noqa: E402

CACHE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("web-answers-cache")
RULES = (
    " Use the tools for every fact and do the arithmetic with code; do not guess. End with one "
    "line: ANSWER: <value>"
)


def get(url: str) -> str:
    path = CACHE / hashlib.sha256(url.encode()).hexdigest()
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        time.sleep(0.4)  # these are free services
        request = urllib.request.Request(url, headers={"User-Agent": "benchmark-answers/1.0"})
        with urllib.request.urlopen(request, timeout=60) as response:
            path.write_bytes(response.read())
    return path.read_bytes().decode("utf-8-sig", "replace")


# -- Nobel laureates' ages -----------------------------------------------------------------------

FIELDS = {"phy": "Physics", "che": "Chemistry", "med": "Physiology or Medicine"}


def wikidata_births() -> dict[str, set[str]]:
    query = (
        "SELECT ?id ?born WHERE { ?p wdt:P8024 ?id; p:P569/psv:P569 ?v . "
        "?v wikibase:timeValue ?born; wikibase:timePrecision 11 }"
    )
    url = "https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(query)
    births: dict[str, set[str]] = {}
    for row in json.loads(get(url))["results"]["bindings"]:
        births.setdefault(row["id"]["value"], set()).add(row["born"]["value"][:10])
    return births


def nobel(fields: tuple[str, ...], first: int, last: int) -> tuple[str, str]:
    """Second source: Wikidata must give the same birth dates."""
    days, elsewhere = [], wikidata_births()
    for field in fields:
        for year in range(first, last + 1):
            url = (
                "https://api.nobelprize.org/2.1/laureates?limit=25"
                f"&nobelPrizeYear={year}&nobelPrizeCategory={field}"
            )
            for person in json.loads(get(url))["laureates"]:
                born = person["birth"]["date"]  # a KeyError here means an organisation
                assert elsewhere[person["id"]] == {born}, (person["knownName"], year, born)
                days.append((date(year, 12, 10) - date.fromisoformat(born)).days)
    mean = Fraction(sum(days), len(days))
    print("   people:", len(days))
    assert abs(mean % 1 - Fraction(1, 2)) > Fraction(1, 50), "too close to a rounding edge"
    prizes = " or the ".join(f"Nobel Prize in {FIELDS[field]}" for field in fields)
    return (
        f"Take everyone who was awarded the {prizes} for the years {first} to {last}, both "
        "included. For each person count the days from their date of birth to 10 December of the "
        "year they were awarded it. What is the average number of days, rounded to a whole "
        "number?",
        str(round(mean)),
    )


# -- RFCs that replaced each other ---------------------------------------------------------------


def rfcs(*start: int) -> tuple[str, str]:
    """Second source: the RFC Editor's index file must agree with its record of each RFC."""
    spaces = {"r": "https://www.rfc-editor.org/rfc-index"}
    index = {}
    for item in ET.fromstring(get("https://www.rfc-editor.org/rfc-index.xml")).findall(
        "r:rfc-entry", spaces
    ):
        after = sorted(
            int(e.text[3:])
            for kind in ("obsoleted-by", "updated-by")
            for e in item.findall(f"r:{kind}/r:doc-id", spaces)
        )
        pages = item.find("r:page-count", spaces)
        number = int(item.find("r:doc-id", spaces).text[3:])
        index[number] = (int(pages.text) if pages is not None else None, after)
    seen: set[int] = set()
    todo, total, rounds = set(start), 0, 0
    while todo:
        rounds += 1
        seen |= todo
        found: set[int] = set()
        for n in todo:
            page = json.loads(get(f"https://www.rfc-editor.org/rfc/rfc{n}.json"))
            after = [int(x.strip()[3:]) for x in page["obsoleted_by"] + page["updated_by"]]
            assert (int(page["page_count"]), sorted(after)) == index[n], n
            total += int(page["page_count"])
            found |= set(after)
        todo = found - seen
    listed = f"RFC {start[0]}"
    if len(start) > 1:
        listed = ", ".join(f"RFC {n}" for n in start[:-1]) + f" and RFC {start[-1]}"
    print("   RFCs:", len(seen), "in", rounds, "rounds")
    return (
        f"Start with {listed}. Whenever the RFC Editor lists an RFC as obsoleted by or updated by "
        "other RFCs, add those too, and go on until no new RFC is added. What is the total number "
        "of pages of all these RFCs, the ones you started with included, each counted once? The "
        "page count and the later RFCs are the ones in the RFC Editor's record of each RFC, which "
        "is at https://www.rfc-editor.org/rfc/rfcN.json with the RFC's number for N.",
        str(total),
    )


# -- Formula 1 seasons scored again --------------------------------------------------------------

NOW = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)
THEN = (10, 6, 4, 3, 2, 1)  # 1991 to 2002, every race counted


def season(year: int) -> dict[str, list[int]]:
    """Each driver's finishing places. Check: the old points give the official final standings."""
    places: dict[str, list[int]] = {}
    offset, total = 0, 1
    while offset < total:
        url = f"https://api.jolpi.ca/ergast/f1/{year}/results.json?limit=100&offset={offset}"
        data = json.loads(get(url))["MRData"]
        total = int(data["total"])
        offset += 100
        for race in data["RaceTable"]["Races"]:
            for r in race["Results"]:
                if r["positionText"].isdigit():
                    places.setdefault(r["Driver"]["driverId"], []).append(int(r["position"]))
    url = f"https://api.jolpi.ca/ergast/f1/{year}/driverStandings.json?limit=100"
    table = json.loads(get(url))["MRData"]["StandingsTable"]["StandingsLists"][0]["DriverStandings"]
    for row in table:
        driver = row["Driver"]["driverId"]
        mine = score(places.get(driver, []), THEN)
        assert mine == float(row["points"]), (year, driver, mine, row["points"])
    return places


def score(places: list[int], points: tuple[int, ...]) -> int:
    return sum(points[p - 1] for p in places if p <= len(points))


def formula1(first: int, last: int, *drivers: tuple[str, str]) -> tuple[str, str]:
    totals = {
        name: sum(score(season(y).get(key, []), NOW) for y in range(first, last + 1))
        for key, name in drivers
    }
    print("  ", totals)
    assert all(totals.values())
    names = [name for _, name in drivers]
    return (
        f"Score the Formula One seasons {first} to {last} again with 25, 18, 15, 12, 10, "
        "8, 6, 4, 2 and 1 points for the first ten places of every Grand Prix, by its official "
        "classification: every race counts, with nothing extra for fastest laps, pole positions "
        "or anything else. How many points do "
        f"{', '.join(names[:-1])} and {names[-1]} get over these seasons, all of them added up?",
        str(sum(totals.values())),
    )


# -- football tables ranked again ----------------------------------------------------------------


def ranked(year: int, win: int) -> list[str]:
    points: Counter[str] = Counter()
    scored: Counter[str] = Counter()
    difference: Counter[str] = Counter()
    code = f"{year % 100:02}{(year + 1) % 100:02}"
    played = 0
    for row in csv.DictReader(
        get(f"https://www.football-data.co.uk/mmz4281/{code}/E0.csv").splitlines()
    ):
        if not row.get("HomeTeam"):
            continue
        played += 1
        home, away = int(row["FTHG"]), int(row["FTAG"])
        for team, a, b in ((row["HomeTeam"], home, away), (row["AwayTeam"], away, home)):
            points[team] += win if a > b else a == b
            scored[team] += a
            difference[team] += a - b
    assert played == 380, (year, played)
    keys = {team: (points[team], difference[team], scored[team]) for team in points}
    assert len(set(keys.values())) == 20, "two clubs are level on everything"
    return sorted(keys, key=lambda team: keys[team], reverse=True)


def football(first: int, last: int) -> tuple[str, str]:
    moved = 0
    for year in range(first, last + 1):
        old, new = ranked(year, 3), ranked(year, 2)
        moved += sum(a != b for a, b in zip(old, new, strict=True))
        print("  ", year, "champion", old[0], "last", old[-3:])
    return (
        f"Take the final tables of the Premier League (England) for the {last - first + 1} seasons "
        f"from {first}-{(first + 1) % 100:02} to {last}-{(last + 1) % 100:02}. Rank the 20 clubs "
        "of each season again with 2 points for a win instead of 3 and 1 for a draw; if points "
        "are level the better goal difference comes first, then more goals scored. Counting all "
        "these seasons together, how many times does a club end in another position than in the "
        "real final table?",
        str(moved),
    )


def goals(first: int, last: int, *clubs: str) -> tuple[str, str]:
    total = matches = 0
    for year in range(first, last + 1):
        code = f"{year % 100:02}{(year + 1) % 100:02}"
        for row in csv.DictReader(
            get(f"https://www.football-data.co.uk/mmz4281/{code}/E0.csv").splitlines()
        ):
            if row.get("HomeTeam") in clubs and row["AwayTeam"] in clubs:
                matches += 1
                total += int(row["FTHG"]) + int(row["FTAG"])
    assert matches == len(clubs) * (len(clubs) - 1) * (last - first + 1), (matches, clubs)
    print("   matches:", matches)
    names = [CLUBS.get(club, club) for club in clubs]
    return (
        f"Take the {last - first + 1} Premier League (England) seasons from "
        f"{first}-{(first + 1) % 100:02} to {last}-{(last + 1) % 100:02}, and in them only the "
        f"league matches that {', '.join(names[:-1])} and {names[-1]} played against each other: "
        "each pair meets twice a season, once at each ground. How many goals were scored in all "
        "these matches together, by both sides?",
        str(total),
    )


CLUBS = {
    "Blackburn": "Blackburn Rovers", "Bolton": "Bolton Wanderers",
    "Brighton": "Brighton & Hove Albion", "Charlton": "Charlton Athletic", "Leeds": "Leeds United",
    "Leicester": "Leicester City", "Man City": "Manchester City",
    "Man United": "Manchester United", "Newcastle": "Newcastle United", "Stoke": "Stoke City",
    "Swansea": "Swansea City", "Tottenham": "Tottenham Hotspur",
    "West Brom": "West Bromwich Albion", "West Ham": "West Ham United", "Wigan": "Wigan Athletic",
    "Wolves": "Wolverhampton Wanderers",
}

D = {
    ("ralf" if key == "ralf_schumacher" else key.rpartition("_")[2]): (key, name)
    for key, name in (
        ("damon_hill", "Damon Hill"), ("michael_schumacher", "Michael Schumacher"),
        ("hakkinen", "Mika Häkkinen"), ("coulthard", "David Coulthard"),
        ("berger", "Gerhard Berger"), ("alesi", "Jean Alesi"),
        ("barrichello", "Rubens Barrichello"), ("irvine", "Eddie Irvine"),
        ("frentzen", "Heinz-Harald Frentzen"), ("fisichella", "Giancarlo Fisichella"),
        ("patrese", "Riccardo Patrese"), ("brundle", "Martin Brundle"),
        ("herbert", "Johnny Herbert"), ("villeneuve", "Jacques Villeneuve"),
        ("button", "Jenson Button"), ("trulli", "Jarno Trulli"),
        ("blundell", "Mark Blundell"), ("panis", "Olivier Panis"),
        ("ralf_schumacher", "Ralf Schumacher"), ("salo", "Mika Salo"),
        ("wendlinger", "Karl Wendlinger"), ("comas", "Érik Comas"),
    )
}

Case = tuple[Callable[..., tuple[str, str]], tuple]
# Two kinds. In a pilot every mode was right on Nobel prizes, RFCs and league tables, so those
# questions could not tell the modes apart.
FINAL: dict[str, Case] = {
    "formula1-1": (formula1, (1992, 1994, *(D[d] for d in (
        "patrese", "berger", "alesi", "brundle", "schumacher")))),
    "formula1-2": (formula1, (1993, 1995, *(D[d] for d in (
        "hill", "schumacher", "alesi", "blundell", "herbert")))),
    "formula1-3": (formula1, (1998, 2000, *(D[d] for d in (
        "hakkinen", "coulthard", "irvine", "fisichella", "villeneuve")))),
    "formula1-4": (formula1, (2000, 2002, *(D[d] for d in (
        "barrichello", "button", "trulli", "frentzen", "coulthard")))),
    "formula1-5": (formula1, (1994, 1996, *(D[d] for d in (
        "berger", "hakkinen", "barrichello", "panis", "coulthard")))),
    "formula1-6": (formula1, (1992, 1994, *(D[d] for d in (
        "hakkinen", "hill", "herbert", "wendlinger", "comas")))),
    "formula1-7": (formula1, (1995, 1997, *(D[d] for d in (
        "irvine", "alesi", "salo", "coulthard", "frentzen")))),
    "formula1-8": (formula1, (1997, 1999, *(D[d] for d in (
        "fisichella", "ralf", "trulli", "barrichello", "hill")))),
    "formula1-9": (formula1, (1999, 2001, *(D[d] for d in (
        "hakkinen", "irvine", "ralf", "trulli", "villeneuve")))),
    "formula1-10": (formula1, (2000, 2002, *(D[d] for d in (
        "fisichella", "irvine", "ralf", "villeneuve", "schumacher")))),
    "goals-1": (goals, (1995, 1998, "Arsenal", "Aston Villa", "Chelsea",
        "Everton", "Newcastle")),
    "goals-2": (goals, (1997, 2000, "Leeds", "Leicester", "Liverpool",
        "Tottenham", "West Ham")),
    "goals-3": (goals, (1999, 2002, "Arsenal", "Everton", "Man United",
        "Southampton", "Sunderland")),
    "goals-4": (goals, (2001, 2004, "Blackburn", "Bolton", "Charlton",
        "Fulham", "Middlesbrough")),
    "goals-5": (goals, (2003, 2006, "Aston Villa", "Blackburn", "Man City",
        "Newcastle", "Portsmouth")),
    "goals-6": (goals, (2008, 2011, "Everton", "Fulham", "Stoke",
        "Sunderland", "Wigan")),
    "goals-7": (goals, (2010, 2013, "Aston Villa", "Liverpool", "Man City",
        "Newcastle", "West Brom")),
    "goals-8": (goals, (2012, 2015, "Chelsea", "Southampton", "Stoke",
        "Swansea", "West Ham")),
    "goals-9": (goals, (2015, 2018, "Bournemouth", "Crystal Palace", "Leicester",
        "Southampton", "Watford")),
    "goals-10": (goals, (2019, 2022, "Arsenal", "Brighton", "Leicester",
        "Tottenham", "Wolves")),
}
PILOT: dict[str, Case] = {
    "nobel-p": (nobel, (("che", "med"), 1961, 1970)),
    "rfcs-p": (rfcs, (1130, 1310)),
    "rfcsb-p": (rfcs, (1590,)),
    "formula1-p": (formula1, (1996, 1998, *(D[d] for d in (
        "irvine", "frentzen", "alesi", "villeneuve", "herbert")))),
    "football-p": (football, (2005, 2008)),
    "goals-p": (goals, (2005, 2007, "Arsenal", "Aston Villa", "Chelsea", "Everton", "Liverpool",
                        "Man United", "Tottenham")),
    "goalsb-p": (goals, (2005, 2008, "Arsenal", "Chelsea", "Liverpool", "Man United",
                         "Tottenham")),
}


def main() -> None:
    for name, file, made in (
        ("web-code@1", "tasks_web.yaml", FINAL),
        ("web-code-pilot@1", "tasks_pilot.yaml", PILOT),
    ):
        cases = []
        for case, (make, args) in made.items():
            text, answer = make(*args)
            print(f"{case}: {answer}")
            cases.append(
                {
                    "name": case,
                    "inputs": {"agent": "bench.researcher", "input": text + RULES},
                    # "+29" is as good as "29"
                    "evaluators": [{"Matches": pattern(answer).replace("`$]*", "`$+]*", 1)}],
                }
            )
        body = yaml.safe_dump(
            {"name": name, "cases": cases}, sort_keys=False, width=96, allow_unicode=True
        )
        Path(__file__).with_name(file).write_text(
            "# Generated by bench/web/make_web_tasks.py; edit that file instead.\n" + body,
            encoding="utf-8",
            newline="\n",
        )


if __name__ == "__main__":
    main()
