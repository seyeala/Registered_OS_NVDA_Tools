"""Write the web and code task sets: tasks_web.yaml (20 questions) and tasks_pilot.yaml (5, of the
same kinds). Needs the network, not a key:

    uv run python bench/web/make_web_tasks.py CACHE_DIR

Every answer is computed from an official data feed, and checked against a second one where the
comments say so. All facts are about the past, so the answers should not change; downloads are kept
in CACHE_DIR."""

from __future__ import annotations

import csv
import hashlib
import json
import re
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

FIELDS = {"phy": "Physics", "che": "Chemistry", "med": "Physiology or Medicine",
          "eco": "Economic Sciences"}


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


def nobel(field: str, first: int, last: int) -> tuple[str, str]:
    """Second source: Wikidata must give the same birth dates."""
    days, elsewhere = [], wikidata_births()
    for year in range(first, last + 1):
        url = (
            "https://api.nobelprize.org/2.1/laureates?limit=25"
            f"&nobelPrizeYear={year}&nobelPrizeCategory={field}"
        )
        for person in json.loads(get(url))["laureates"]:
            born = person["birth"]["date"]  # a KeyError here means an organisation
            assert elsewhere[person["id"]] == {born}, (person["knownName"], born)
            days.append((date(year, 12, 10) - date.fromisoformat(born)).days)
    mean = Fraction(sum(days), len(days))
    assert abs(mean % 1 - Fraction(1, 2)) > Fraction(1, 50), "too close to a rounding edge"
    prize = f"Nobel Prize in {FIELDS[field]}"
    if field == "eco":
        prize = "Nobel Memorial Prize in Economic Sciences"
    return (
        f"Take everyone who was awarded the {prize} for the years {first} to {last}, both "
        "included. For each person count the days from their date of birth to 10 December of the "
        "year they were awarded it. What is the average number of days, rounded to a whole "
        "number?",
        str(round(mean)),
    )


# -- RFCs that replaced each other ---------------------------------------------------------------


def rfcs(*start: int) -> tuple[str, str]:
    """Second source: the RFC Editor's index file must agree with its pages per RFC."""
    spaces = {"r": "https://www.rfc-editor.org/rfc-index"}
    index = {}
    for item in ET.fromstring(get("https://www.rfc-editor.org/rfc-index.xml")).findall(
        "r:rfc-entry", spaces
    ):
        ids = [int(e.text[3:]) for e in item.findall("r:obsoleted-by/r:doc-id", spaces)]
        pages = item.findtext("r:page-count", None, spaces)
        index[int(item.findtext("r:doc-id", "", spaces)[3:])] = (int(pages or 0), ids)
    todo, seen = list(start), set()
    total = 0
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        page = json.loads(get(f"https://www.rfc-editor.org/rfc/rfc{n}.json"))
        after = [int(x.strip()[3:]) for x in page["obsoleted_by"]]
        assert (int(page["page_count"]), sorted(after)) == (index[n][0], sorted(index[n][1])), n
        total += int(page["page_count"])
        todo += after
    listed = ", ".join(f"RFC {n}" for n in start[:-1]) + f" and RFC {start[-1]}"
    print("   RFCs:", sorted(seen))
    return (
        f"Start with {listed}. Whenever the RFC Editor lists an RFC as obsoleted by other RFCs, "
        "add those too, and go on until no new RFC is added. What is the total number of pages of "
        "all these RFCs, the ones you started with included, each counted once? The page count "
        "and the obsoleting RFCs are the ones in the RFC Editor's record of each RFC, which is at "
        "https://www.rfc-editor.org/rfc/rfcN.json with the RFC's number for N.",
        str(total),
    )


# -- gaps between releases -----------------------------------------------------------------------


def releases(first: str, last: str, *packages: str) -> tuple[str, str]:
    total = 0
    for package in packages:
        found = json.loads(get(f"https://pypi.org/pypi/{package}/json"))["releases"]
        days = sorted(
            {
                date.fromisoformat(min(f["upload_time_iso_8601"] for f in files)[:10])
                for version, files in found.items()
                if files and re.fullmatch(r"\d+(\.\d+)*", version)
            }
        )
        days = [d for d in days if first <= d.isoformat() <= last]
        gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
        print("  ", package, len(days), "release days, longest gap", max(gaps))
        total += max(gaps)
    listed = ", ".join(packages[:-1]) + f" and {packages[-1]}"
    return (
        f"Look at the Python packages {listed} on PyPI. For each, take the final releases (version "
        "numbers made only of digits and dots, so no alpha, beta, rc, dev or post releases; "
        "withdrawn (yanked) ones count) whose first file was uploaded from "
        f"{first} to {last}, dates in UTC. Find the longest gap between two releases that "
        "follow each other in time, in days from one date to the other (the time of day does not "
        "matter). What is the sum of these longest gaps?",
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


def formula1(years: list[int], one: tuple[str, str], other: tuple[str, str]) -> tuple[str, str]:
    totals = [sum(score(season(y).get(d[0], []), NOW) for y in years) for d in (one, other)]
    print("  ", one[1], totals[0], other[1], totals[1])
    return (
        f"Score the Formula One seasons {years[0]} to {years[-1]} again with 25, 18, 15, 12, 10, "
        "8, 6, 4, 2 and 1 points for the first ten places of every Grand Prix, by its official "
        "classification: every race counts, with nothing extra for fastest laps, pole positions "
        "or anything else. Over these seasons "
        f"together, how many points more does {one[1]} get than {other[1]}? Give a negative "
        f"number if {other[1]} gets more.",
        str(totals[0] - totals[1]),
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


HILL, SCHUMACHER = ("damon_hill", "Damon Hill"), ("michael_schumacher", "Michael Schumacher")
HAKKINEN, COULTHARD = ("hakkinen", "Mika Häkkinen"), ("coulthard", "David Coulthard")
BERGER, ALESI = ("berger", "Gerhard Berger"), ("alesi", "Jean Alesi")
BARRICHELLO, RALF = ("barrichello", "Rubens Barrichello"), ("ralf_schumacher", "Ralf Schumacher")
IRVINE, FRENTZEN = ("irvine", "Eddie Irvine"), ("frentzen", "Heinz-Harald Frentzen")

Case = tuple[Callable[..., tuple[str, str]], tuple]
FINAL: dict[str, Case] = {
    "nobel-1": (nobel, ("phy", 1996, 2002)),
    "nobel-2": (nobel, ("che", 2010, 2016)),
    "nobel-3": (nobel, ("med", 1988, 1995)),
    "nobel-4": (nobel, ("eco", 1998, 2006)),
    "rfcs-1": (rfcs, (2616, 2617, 2246)),
    "rfcs-2": (rfcs, (821, 822, 1521)),
    "rfcs-3": (rfcs, (1883, 1889, 1771, 2459)),
    "rfcs-4": (rfcs, (2327, 2543, 1738, 1510)),
    "releases-1": (releases, ("2018-01-01", "2023-12-31", "attrs", "click", "flask")),
    "releases-2": (releases, ("2019-01-01", "2024-12-31", "httpx", "pluggy", "packaging")),
    "releases-3": (releases, ("2017-01-01", "2022-12-31", "jinja2", "markupsafe", "itsdangerous")),
    "releases-4": (releases, ("2018-01-01", "2024-06-30", "tomli", "iniconfig", "idna", "six")),
    "formula1-1": (formula1, ([1994, 1995, 1996], HILL, SCHUMACHER)),
    "formula1-2": (formula1, ([1998, 1999, 2000], HAKKINEN, COULTHARD)),
    "formula1-3": (formula1, ([1992, 1993, 1994, 1995], BERGER, ALESI)),
    "formula1-4": (formula1, ([2000, 2001, 2002], BARRICHELLO, RALF)),
    "football-1": (football, (1997, 1999)),
    "football-2": (football, (2000, 2002)),
    "football-3": (football, (2004, 2006)),
    "football-4": (football, (2010, 2012)),
}
PILOT: dict[str, Case] = {
    "nobel-p": (nobel, ("che", 1995, 1999)),
    "rfcs-p": (rfcs, (1305, 1541, 2138)),
    "releases-p": (releases, ("2018-01-01", "2022-12-31", "werkzeug", "pyyaml", "zipp")),
    "formula1-p": (formula1, ([1996, 1997, 1998], IRVINE, FRENTZEN)),
    "football-p": (football, (2007, 2008)),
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
