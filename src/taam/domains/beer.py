"""Beer: turns a menu line into the numbers the preference model reads.

Profiler chain (D-002): the beer's own labelled profile if the local catalog has
it, else the average of its style (option E), else a neutral vector. The result
says which one was used, because a style-average beer cannot be told apart from
its neighbours and the caller should know.
"""

from __future__ import annotations

import difflib
import json
import pathlib
import re
import sqlite3
from dataclasses import dataclass
from functools import cache

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent

# What menus say -> the taxonomy the model was fitted on. Newer or local style
# names point at their closest 2012 relative; that is an approximation.
STYLE_ALIASES = {
    "ipa": "IPA - American", "india pale ale": "IPA - American", "west coast ipa": "IPA - American",
    "session ipa": "Pale Ale - American", "neipa": "IPA - New England", "hazy ipa": "IPA - New England",
    "new england ipa": "IPA - New England", "double ipa": "IPA - Imperial", "dipa": "IPA - Imperial",
    "imperial ipa": "IPA - Imperial", "triple ipa": "IPA - Imperial", "black ipa": "IPA - Black / Cascadian Dark Ale",
    "english ipa": "IPA - English", "belgian ipa": "IPA - Belgian", "white ipa": "IPA - Belgian",
    "ipl": "Lager - India Pale Lager (IPL)", "pale ale": "Pale Ale - American", "apa": "Pale Ale - American",
    "american pale ale": "Pale Ale - American", "english pale ale": "Pale Ale - English",
    "belgian pale ale": "Pale Ale - Belgian", "bitter": "Bitter - English",
    "esb": "Bitter - English Extra Special / Strong Bitter (ESB)", "lager": "Lager - European Pale",
    "pale lager": "Lager - European Pale", "light lager": "Lager - Light", "dark lager": "Lager - Munich Dunkel",
    "dunkel": "Lager - Munich Dunkel", "amber lager": "Lager - American Amber / Red", "helles": "Lager - Helles",
    "strong lager": "Lager - European Strong", "vienna lager": "Lager - Vienna", "schwarzbier": "Lager - Schwarzbier",
    "marzen": "Lager - Märzen / Oktoberfest", "oktoberfest": "Lager - Märzen / Oktoberfest",
    "kellerbier": "Lager - Kellerbier / Zwickelbier", "unfiltered lager": "Lager - Kellerbier / Zwickelbier",
    "pils": "Pilsner - German", "pilsner": "Pilsner - German", "pilsener": "Pilsner - German",
    "czech pilsner": "Pilsner - Bohemian / Czech", "bohemian pilsner": "Pilsner - Bohemian / Czech",
    "wheat": "Wheat Beer - Hefeweizen", "wheat beer": "Wheat Beer - Hefeweizen", "weiss": "Wheat Beer - Hefeweizen",
    "weissbier": "Wheat Beer - Hefeweizen", "hefeweizen": "Wheat Beer - Hefeweizen", "weizen": "Wheat Beer - Hefeweizen",
    "wit": "Wheat Beer - Witbier", "witbier": "Wheat Beer - Witbier", "belgian white": "Wheat Beer - Witbier",
    "belgian wheat": "Wheat Beer - Witbier", "dunkelweizen": "Wheat Beer - Dunkelweizen", "stout": "Stout - American",
    "dry stout": "Stout - Irish Dry", "irish stout": "Stout - Irish Dry", "imperial stout": "Stout - Russian Imperial",
    "pastry stout": "Stout - American Imperial", "milk stout": "Stout - Sweet / Milk", "oatmeal stout": "Stout - Oatmeal",
    "porter": "Porter - American", "baltic porter": "Porter - Baltic", "amber": "Red Ale - American Amber / Red",
    "amber ale": "Red Ale - American Amber / Red", "red ale": "Red Ale - American Amber / Red",
    "irish red ale": "Red Ale - Irish", "brown ale": "Brown Ale - American", "blonde": "Blonde Ale - American",
    "blonde ale": "Blonde Ale - American", "blond": "Blonde Ale - American", "golden ale": "Blonde Ale - American",
    "belgian blonde": "Blonde Ale - Belgian", "abbey blond": "Blonde Ale - Belgian", "tripel": "Tripel",
    "triple": "Tripel", "dubbel": "Dubbel", "quad": "Quadrupel (Quad)", "quadrupel": "Quadrupel (Quad)",
    "belgian strong": "Strong Ale - Belgian Pale", "belgian strong golden ale": "Strong Ale - Belgian Pale",
    "belgian strong dark ale": "Strong Ale - Belgian Dark", "strong ale": "Strong Ale - American",
    "saison": "Farmhouse Ale - Saison", "farmhouse ale": "Farmhouse Ale - Saison", "sour": "Sour - Berliner Weisse",
    "sour ale": "Wild Ale", "fruited sour": "Lambic - Fruit", "kettle sour": "Sour - Berliner Weisse",
    "berliner weisse": "Sour - Berliner Weisse", "gose": "Sour - Gose", "lambic": "Lambic - Traditional",
    "kriek": "Lambic - Fruit", "framboise": "Lambic - Fruit", "gueuze": "Lambic - Gueuze", "geuze": "Lambic - Gueuze",
    "flanders red": "Sour - Flanders Red Ale", "fruit beer": "Fruit and Field Beer", "bock": "Bock - Traditional",
    "doppelbock": "Bock - Doppelbock", "weizenbock": "Bock - Weizenbock", "barleywine": "Barleywine - American",
    "barley wine": "Barleywine - American", "kolsch": "Kölsch", "altbier": "Altbier", "cream ale": "Cream Ale",
    "scotch ale": "Scotch Ale / Wee Heavy", "wee heavy": "Scotch Ale / Wee Heavy", "rauchbier": "Lager - Rauchbier",
    "mild ale": "Mild Ale - English Dark", "mild": "Mild Ale - English Dark",
    "smoked beer": "Smoked Beer", "non alcoholic": "Low Alcohol Beer", "alcohol free": "Low Alcohol Beer",
}


@dataclass(frozen=True)
class Described:
    """A drink as the model sees it."""

    x: np.ndarray
    group: str
    style: str | None
    abv: float | None
    source: str                 # own-profile | style-average | neutral
    community: float | None     # 1-5, raw
    community_n: int
    matched: str | None         # catalog row used, so a wrong match is visible


# Apostrophes, geresh and gershayim are spelling noise: ג'מס, ג׳מס and גמס are one brewery.
_MARKS = str.maketrans("", "", "'`\u2018\u2019\u201c\u201d\"\u05f3\u05f4")


def normalise(text: str) -> str:
    folded = text.lower().replace("ö", "o").replace("ä", "a").replace("ü", "u").replace("é", "e")
    return " ".join(re.findall(r"[a-z0-9.\u0590-\u05ff]+", folded.translate(_MARKS).replace("-", " ")))


@cache
def model() -> dict:
    return json.loads((HERE / "beer_model.json").read_text(encoding="utf-8"))


# Said on menus around a name, never part of which beer it is.
_NOISE = {"beer", "brewery", "בירה", "הבירה", "בירת", "מבשלת", "the"}

# Words that name a kind of beer. A name made only of these is not a particular beer.
_KINDS = {w for alias in STYLE_ALIASES for w in alias.split()} | {
    "green", "black", "red", "fest", "israeli", "winter", "double", "cream", "hoppy", "modern",
    "wine", "barley", "rice", "bavarian", "scottish", "oatmeal", "pumpkin", "fruited",
    "grodziskie", "neipa", "session", "gold", "wild", "helles", "marzen", "dunkel", "בהירה",
    "כהה", "אדמונית", "לבנה", "בלונד", "בלונדינית", "אמבר", "אייל", "פייל", "לאגר", "סטאוט",
    "פורטר", "חיטה", "טריפל", "פילס", "פילזנר", "בלגית", "בלאק", "סשן", "דאבל", "דונקל", "מרצן",
    "סייזון", "בווארית",
}


def _key(text: str) -> frozenset[str]:
    """Word order does not matter: "IPA שפירא" is "שפירא IPA"."""
    words = frozenset(normalise(text).split())
    return words - _NOISE or words


@cache
def _local() -> dict[frozenset[str], dict]:
    """Every spelling of a hand-checked beer -> its facts. First entry wins a clash."""
    table: dict[frozenset[str], dict] = {}
    for b in json.loads((HERE / "common_imports.json").read_text(encoding="utf-8"))["beers"]:
        for alias in [b["name"], *b["aliases"]]:
            table.setdefault(_key(alias), b)
    for brewery in json.loads((HERE / "israeli_beers.json").read_text(encoding="utf-8"))["breweries"]:
        for b in brewery["beers"]:
            facts = {**b, "maker": brewery["brewery"]}
            # a short name such as "Blonde" means nothing until the brewery is named too
            makers = [brewery["brewery"], *brewery["aliases"]]
            alone = [s for s in b["short"] if b.get("unique") and not _key(s) <= _KINDS]
            for alias in [b["name"], *alone, *(f"{m} {s}" for m in makers for s in b["short"])]:
                table.setdefault(_key(alias), facts)
    return table


def resolve_style(text: str | None) -> str | None:
    """Map a menu's style wording onto the fitted taxonomy; None if it means nothing here."""
    if not text:
        return None
    styles = model()["styles"]
    by_name = {normalise(s): s for s in styles}
    key = normalise(text)
    for candidate in (key, key.removesuffix(" beer"), key.removesuffix(" ale")):
        if candidate in by_name:
            return by_name[candidate]
        if candidate in STYLE_ALIASES:
            return STYLE_ALIASES[candidate]
    # longest alias contained in the text: "tropical hazy ipa" -> hazy ipa
    inside = [a for a in STYLE_ALIASES if f" {a} " in f" {key} "]
    if inside:
        return STYLE_ALIASES[max(inside, key=len)]
    close = difflib.get_close_matches(key, [*by_name, *STYLE_ALIASES], n=1, cutoff=0.85)
    return by_name.get(close[0], STYLE_ALIASES.get(close[0])) if close else None


@cache
def _breweries() -> list[tuple[list[frozenset[str]], list[dict]]]:
    """Each local brewery: the ways it is spelled, and its beers."""
    local = json.loads((HERE / "israeli_beers.json").read_text(encoding="utf-8"))["breweries"]
    return [([_key(n) for n in [b["brewery"], *b["aliases"]]],
             [{**beer, "maker": b["brewery"]} for beer in b["beers"]]) for b in local]


def _brewery_beers(name: str, maker: str | None) -> tuple[frozenset[str], list[dict]]:
    """The words left once the brewery is recognised, and that brewery's beers."""
    words = _key(f"{maker or ''} {name}")
    for spellings, beers in _breweries():
        for spelling in spellings:
            if spelling <= words:
                return words - spelling, beers
    return words, []


def beers_by(name: str, maker: str | None) -> list[str]:
    """What the built-in list has from this drink's brewery, if it is a local one."""
    return [b["name"] for b in _brewery_beers(name, maker)[1]]


def local_facts(name: str, maker: str | None = None) -> dict | None:
    """Hand-checked local beers and popular imports.

    Exact words of a known spelling first. Failing that, part of a name is enough
    when the brewery is known and only one of its beers fits: "Kapara" from Herzl
    is not one, since two of them say so.
    """
    table = _local()
    exact = table.get(_key(f"{maker or ''} {name}")) or table.get(_key(name))
    if exact:
        return exact
    asked, beers = _brewery_beers(name, maker)
    if not asked or asked <= _KINDS:
        return None
    fits = [b for b in beers if any(asked <= _key(n) for n in [b["name"], *b["short"]])]
    return fits[0] if len(fits) == 1 else None


@cache
def _catalog_rows(path: pathlib.Path, _mtime: float) -> list[tuple[set[str], tuple]]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
        rows = con.execute("SELECT name, maker, style, abv, community, n, profile FROM beer").fetchall()
    return [(set(normalise(f"{r[1]} {r[0]}").split()), r) for r in rows]


def catalog_row(name: str, maker: str, path: pathlib.Path) -> tuple | None:
    """The row with exactly this name and maker."""
    if not path.exists():
        return None
    return next((r for _, r in _catalog_rows(path, path.stat().st_mtime)
                 if r[0] == name and r[1] == maker), None)


# Words that say nothing about WHICH beer it is.
_FILLER = {"beer", "brewery", "brewing", "company", "co.", "co", "brauerei", "brouwerij", "the", "ltd", "ltd.",
           "inc.", "inc", "n.v.", "industries", "and", "bottle", "draft", "draught", "tap"}


# Words a menu drops: "Heineken" is "Heineken Lager Beer". Ignored when the row has
# them and the menu does not; still used when the menu does say them.
_IMPLIED = {"lager", "ale"}


def catalog_match(name: str, maker: str | None, path: pathlib.Path) -> tuple | None:
    """Best catalog row whose words contain every distinctive word of the name.

    Deliberately strict: a missed match costs a little precision, a wrong one
    puts another beer's score in front of the user.
    """
    if not path.exists():
        return None
    wanted = set(normalise(name).split()) - _FILLER
    maker_words = set(normalise(maker or "").split()) - _FILLER
    if not wanted or (len(wanted) == 1 and not maker_words and len(next(iter(wanted))) < 5):
        return None
    best, best_score = None, 0.0
    for words, row in _catalog_rows(path, path.stat().st_mtime):
        if not wanted <= words or (maker_words and not maker_words & words):
            continue
        # Judge on the beer's own name: the brewery's words say nothing about which beer.
        brewer, own = set(normalise(row[1]).split()), set(normalise(row[0]).split()) - _FILLER
        # A word only the brewery has must be the one it goes by: "Lagunitas IPA" is
        # Lagunitas, but "Brooklyn IPA" is not "Greenpoint / Kelso of Brooklyn".
        if wanted - own and normalise(row[1]).split()[0] not in wanted | maker_words:
            continue
        asked = (wanted & own) - brewer or (wanted if own - _IMPLIED == wanted else set())
        missing = len(own - wanted - maker_words - brewer - _IMPLIED)
        # popularity only breaks ties
        score = len(asked) / (len(asked) + missing) + min(row[5], 5000) / 1e6 if asked else 0.0
        if score > best_score:
            best, best_score = row, score
    return best if best_score >= 0.75 else None


def describe(name: str, maker: str | None = None, style: str | None = None,
             abv: float | None = None, catalog: pathlib.Path | None = None) -> Described:
    m = model()
    facts = local_facts(name, maker)
    row = catalog_match(name, maker, catalog) if catalog and not facts else None
    if facts:
        # the hand-checked entry decides which beer this is; the catalog may still know it
        style, abv = facts["style"], abv or facts["abv"]
        known_as = facts.get("catalog", [facts["name"], facts["maker"]])
        row = catalog_row(known_as[0], known_as[1], catalog) if catalog else None
    resolved = resolve_style(style) or (row[2] if row else None) or resolve_style(name)
    if row:
        abv = abv or row[3]
    base = m["styles"].get(resolved) if resolved else None
    centre = m["community_centre"]
    if row and row[6]:
        profile, source = json.loads(row[6]), "own-profile"
    elif base:
        profile, source = base["profile"], "style-average"
    else:
        profile, source = [0.0] * (len(m["features"]) - 3), "neutral"
    prior_score = base["community"] if base else centre
    k, n = m["community_shrink_n"], row[5] if row else 0
    score = (row[4] * n + prior_score * k) / (n + k) if row else prior_score
    abv_used = abv if abv is not None else (base["abv"] if base else m["abv_centre"])
    x = np.array([1.0, score - centre, (abv_used - m["abv_centre"]) / m["abv_scale"], *profile])
    return Described(x=x, group=resolved or "", style=resolved, abv=abv, source=source,
                     community=row[4] if row else None, community_n=n,
                     matched=f"{row[1]} — {row[0]}" if row else (facts["name"] if facts else None))
