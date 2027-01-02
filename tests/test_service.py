"""The loop end to end: menu in, ranking out, rating back, ranking changed."""

from __future__ import annotations

import json
import pathlib
import re

import numpy as np
import pytest
from taam.domains import beer
from taam.recommend.rank import MOODS, chance_better, drivers, rank
from taam.service import Drink, Lookup, Outcome, Taam
from taam.storage import db

MENU = [Drink("Goldstar"), Drink("Maccabee"), Drink("House IPA", style="IPA", abv=6.2),
        Drink("House Stout", style="oatmeal stout", abv=5.5), Drink("House Weiss", style="hefeweizen")]


@pytest.fixture
def taam(tmp_path: pathlib.Path) -> Taam:
    return Taam(tmp_path / "taam.db")


def names(result: dict) -> list[str]:
    return [r["name"] for r in result["ranking"]]


def test_every_style_alias_points_at_a_fitted_style() -> None:
    assert set(beer.STYLE_ALIASES.values()) <= set(beer.model()["styles"])
    for text, style in (("Hazy IPA", "IPA - New England"), ("tropical hazy ipa", "IPA - New England"),
                        ("Hefeweizen", "Wheat Beer - Hefeweizen"), ("Kölsch", "Kölsch")):
        assert beer.resolve_style(text) == style
    assert beer.resolve_style("unknown") is None


def test_shipped_tables_agree_with_the_model() -> None:
    imports = json.loads((beer.HERE / "common_imports.json").read_text(encoding="utf-8"))["beers"]
    for b in imports:
        assert b["style"] in beer.model()["styles"], b["name"]
        for alias in [b["name"], *b["aliases"]]:
            facts = beer.local_facts(alias)
            assert facts is not None and facts["name"] == b["name"], alias


def test_every_local_beer_is_found_by_every_name_it_has() -> None:
    """Also proves no two beers share a spelling, since the loser would resolve to the winner."""
    local = json.loads((beer.HERE / "israeli_beers.json").read_text(encoding="utf-8"))["breweries"]
    for brewery in local:
        for b in brewery["beers"]:
            assert b["style"] in beer.model()["styles"] and b["source"].startswith("http"), b["name"]
            for short in b["short"]:
                for maker in [brewery["brewery"], *brewery["aliases"]]:
                    for asked in ((short, maker), (f"{maker} {short}", None), (f"{short} {maker}", None)):
                        facts = beer.local_facts(*asked)
                        assert facts is not None and facts["name"] == b["name"], asked


def test_a_kind_of_beer_is_not_a_beer() -> None:
    for generic in ("IPA", "Double IPA", "Stout", "חיטה", "Black IPA", "Wheat"):
        assert beer.local_facts(generic) is None, generic
    for asked, name in (("ג׳מס 8.8", "Jem's 8.8"), ("הבירה המכוערת", "Srigim The Ugly Beer"),
                        ("IPA שפירא", "Shapiro IPA"), ("בינדי", "BeerBazaar Bindi")):
        facts = beer.local_facts(asked)
        assert facts is not None and facts["name"] == name


def test_part_of_a_name_is_enough_only_when_it_is_unambiguous(taam: Taam) -> None:
    for asked, name in ((("Ugly", "Srigim"), "Srigim The Ugly Beer"), (("Jasmin", "Schnitt"), "Schnitt Tea Party Jasmin Green Tea"),
                        (("What Was Was", "Shnit"), "Schnitt What Was Was")):
        facts = beer.local_facts(*asked)
        assert facts is not None and facts["name"] == name
    for asked in (("Kapara", "Herzl"), ("Ale", "Alexander"), ("Kapara", "Somewhere Else")):
        assert beer.local_facts(*asked) is None, asked
    with pytest.raises(ValueError, match="Herzl Six Percent Kapara"):
        taam.recommend([Drink("Kapara", "Herzl")])


def test_a_lookup_is_kept_and_beats_a_later_guess(taam: Taam) -> None:
    with pytest.raises(ValueError, match="save_beer"):
        taam.recommend([Drink("Desert Fog", "Dune"), *MENU])
    page = "https://dune.example/fog"
    taam.save_beer(Lookup("Desert Fog", "gueuze", page, "Dune Brewery", 7.1, flavours=["lemon"]))
    line = next(r for r in taam.recommend([Drink("Desert Fog", "Dune", "stout"), *MENU])["ranking"]
                if r["name"] == "Desert Fog")
    assert line["style_used"] == "Lambic - Gueuze" and line["abv"] == 7.1
    assert line["looked_up_at"] == page and line["described_as"] == "lemon"
    with db.connect(taam.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM item WHERE name = 'Desert Fog'").fetchone()[0] == 1


def test_worth_looking_up_and_replacing_a_ranking(taam: Taam) -> None:
    menu = [*MENU, Drink("Night Shift", style="porter")]
    first = taam.recommend(menu)
    assert first["worth_looking_up"] == ["House Weiss", "Night Shift"]       # the two with no ABV
    assert f"replaces={first['recommendation_id']}" in first["next_step"]
    taam.save_beer(Lookup("Night Shift", "baltic porter", "label", abv=8.5))
    second = taam.recommend(menu, replaces=first["recommendation_id"])
    assert second["worth_looking_up"] == ["House Weiss"]
    assert [p["recommendation_id"] for p in taam.pending()] == [second["recommendation_id"]]
    taam.choose(second["recommendation_id"], "Night Shift")
    with pytest.raises(ValueError, match="already acted on"):
        taam.recommend(menu, replaces=second["recommendation_id"])


def test_a_lookup_needs_a_real_source_and_style(taam: Taam) -> None:
    for source in ("https://untappd.com/b/x/1", "https://www.untappd.com/b/x/1", "I remember it"):
        with pytest.raises(ValueError, match="source"):
            taam.save_beer(Lookup("X", "IPA", source))
    with pytest.raises(ValueError, match="closest known"):
        taam.save_beer(Lookup("X", "zzz pale", "label"))
    assert taam.save_beer(Lookup("Goldstar", "IPA", "label"))["saved"] is False


def test_built_in_facts_beat_what_was_passed(taam: Taam) -> None:
    line = taam.recommend([Drink("What Was Was", "Schnitt", "unknown")])["ranking"][0]
    assert line["style_used"] == "IPA - New England"
    with db.connect(taam.db_path) as con:
        assert con.execute("SELECT style FROM item").fetchone()["style"] == "IPA - New England"


def test_hebrew_names_resolve_and_stay_distinct(taam: Taam) -> None:
    facts = beer.local_facts("גולדסטאר")
    assert facts is not None and facts["name"] == "Goldstar"
    assert db.identity_key("אדמונית", "Malka") != db.identity_key("בלונדינית", "Malka")
    taam.log(Drink("גולדסטאר"), Outcome(8))
    taam.log(Drink("Goldstar", maker="Tempo"), Outcome(6))
    with db.connect(taam.db_path) as con:
        assert con.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 1


def test_catalog_match_is_strict(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "catalog.db"
    with db.sqlite3.connect(path) as con:
        con.execute("CREATE TABLE beer (name, maker, style, abv, community, n, profile)")
        con.executemany("INSERT INTO beer VALUES (?,?,?,?,?,?,NULL)", [
            ("Heineken Lager Beer", "Heineken Nederland B.V.", "Lager - European Pale", 5.0, 2.9, 900),
            ("Heineken Dark Lager", "Heineken Nederland B.V.", "Lager - European Dark", 5.0, 3.1, 200),
            ("Alexander Rodenbach", "Brouwerij Rodenbach", "Sour - Flanders Red Ale", 5.0, 4.4, 54),
            ("Kelso IPA", "Greenpoint / Kelso of Brooklyn", "IPA - American", 6.0, 3.8, 40),
            ("Orange Blossom Pilsner", "Orange Blossom Pilsner LLC", "Fruit and Field Beer", 5.0, 3.2, 90),
            ("Lagunitas IPA", "Lagunitas Brewing Company", "IPA - American", 6.2, 4.0, 900)])
    for asked, found in (("Heineken", "Heineken Lager Beer"), ("Lagunitas IPA", "Lagunitas IPA"),
                         ("Brooklyn IPA", None), ("Orange", None)):
        match = beer.catalog_match(asked, None, path)
        assert (match[0] if match else None) == found, asked
    assert beer.catalog_match("Alexander Blonde", "Alexander", path) is None
    assert beer.catalog_match("Heineken", "Tuborg", path) is None
    assert beer.catalog_match("Heineken", None, tmp_path / "missing.db") is None


def test_recommend_ranks_everything_once(taam: Taam) -> None:
    result = taam.recommend([*MENU, Drink("גולדסטאר")])
    assert sorted(names(result)) == sorted(d.name for d in MENU)
    predicted = [r["predicted_0_to_10"] for r in result["ranking"]]
    assert predicted == sorted(predicted, reverse=True)
    assert all(0 <= p <= 10 for p in predicted) and result["ranking"][0]["plus_minus"] > 0
    assert 0.5 <= result["chance_top_beats_second"] <= 1


def test_bad_input_is_explained(taam: Taam) -> None:
    with pytest.raises(ValueError, match="no style known for: Mystery"):
        taam.recommend([Drink("Mystery"), *MENU])
    assert taam.pending() == []         # a refused menu leaves nothing behind
    assert len(taam.recommend([Drink("Mystery", style="unknown")])["ranking"]) == 1
    with pytest.raises(ValueError, match="no drinks"):
        taam.recommend([])
    with pytest.raises(ValueError, match="between 0 and 10"):
        taam.log(MENU[0], Outcome(11))
    with pytest.raises(ValueError, match="no recommendation #99"):
        taam.choose(99, "Goldstar")


def test_it_learns_a_taste_the_crowd_does_not_share(taam: Taam) -> None:
    """The population prefers IPA to pale lager. Someone who doesn't must win quickly."""
    before = names(taam.recommend(MENU))
    assert before.index("House IPA") < before.index("Maccabee")
    for i in range(5):
        taam.log(Drink(f"Lager {i}", style="pale lager", abv=5), Outcome(9))
        taam.log(Drink(f"Hop {i}", style="IPA", abv=6), Outcome(3))
    after = names(taam.recommend(MENU))
    assert after.index("Maccabee") < after.index("House IPA")


def test_followup_life_cycle(taam: Taam) -> None:
    rec = taam.recommend(MENU)["recommendation_id"]
    assert [p["recommendation_id"] for p in taam.pending()] == [rec]
    assert taam.pending(overdue_only=True) == []
    assert taam.choose(rec, "weiss", ask_in_minutes=-1)["chosen"] == "House Weiss"
    assert taam.recommend(MENU)["overdue_followups"][0]["chosen"] == "House Weiss"
    done = taam.log(Drink("House Weiss"), Outcome(8, stood_out=["fruity"], notes="banana"), rec)
    assert done["ratings_so_far"] == 1
    assert rec not in [p["recommendation_id"] for p in taam.pending()]
    assert taam.scorecard()["count"] == 1
    taam.dismiss(taam.pending()[0]["recommendation_id"])
    assert taam.pending() == []


def test_history_and_amend(taam: Taam) -> None:
    first = taam.log(MENU[0], Outcome(7, too_much=["sweet"], from_memory=True))["checkin_id"]
    entry = taam.history("gold")[0]
    assert entry["too_much"] == ["sweet"] and entry["tags"] == ["from-memory"]
    assert "stood_out" not in entry         # never asked is not the same as "nothing"
    taam.amend(first, rating=4, notes="flat")
    assert taam.history()[0]["rating"] == 4
    line = next(r for r in taam.recommend(MENU)["ranking"] if r["name"] == "Goldstar")
    assert line["your_past_ratings"][0]["notes"] == "flat"
    assert taam.amend(first, delete=True)["deleted"] and taam.history() == []


def test_palate_admits_ignorance_then_learns(taam: Taam) -> None:
    assert {a["verdict"] for a in taam.palate()["axes"]} == {"no signal yet"}
    for i in range(8):
        taam.log(Drink(f"Sour {i}", style="gueuze"), Outcome(10))
        taam.log(Drink(f"Stout {i}", style="imperial stout"), Outcome(2))
    sour = next(a for a in taam.palate()["axes"] if a["axis"] == "sour")
    assert "more than most people" in sour["verdict"]


def test_other_drinks_learn_separately(taam: Taam) -> None:
    islay = Drink("Lagavulin 16", style="Islay single malt", domain="whisky", abv=43)
    unrated = taam.expected(islay)
    taam.log(Drink("Goldstar"), Outcome(1))
    assert taam.expected(islay) == unrated
    taam.log(Drink("Ardbeg 10", style="Islay single malt", domain="whisky"), Outcome(10))
    assert taam.expected(islay) > unrated


def test_moods() -> None:
    mean, sd, abv = [4.0, 3.9, 3.8], [0.1, 0.6, 0.1], [9.0, 5.0, 4.5]
    first = {m: rank(mean, sd, abv, MOODS[m])[0].index for m in MOODS}
    assert first == {"best": 0, "safe": 0, "explore": 1, "light": 1, "strong": 0}
    assert rank([4.0], [0.1], [None], MOODS["light"])[0].off_mood is False
    assert chance_better(4, 0.1, 3, 0.1) > 0.99 and chance_better(3, 0, 3, 0) == 0.5
    assert drivers(np.array([0.0, 1.0]), np.array([1.0, 1.0]), np.zeros(2), ["a", "b"]) == [("b", 1.0)]


def test_core_never_mentions_a_drink() -> None:
    """CLAUDE.md rule 6, executed instead of remembered."""
    src = pathlib.Path(__file__).resolve().parents[1] / "src" / "taam"
    for path in [*(src / "preference").glob("*.py"), *(src / "recommend").glob("*.py")]:
        assert not re.search(r"\b(beer|whisky|wine|hop\w*|malt\w*)\b", path.read_text(), re.IGNORECASE), path
