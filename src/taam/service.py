"""What taam does, independent of who is asking: recommend, follow up, learn.

The MCP server is a thin shell over this; nothing here knows about MCP. Ratings
are 0-10 for people and 1-5 inside the fitted model, converted at this boundary.
The palate is refitted from the stored ratings on every call — it is one small
linear solve — so there is no trained state that can go stale or be lost.
"""

from __future__ import annotations

import difflib
import json
import pathlib
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import numpy as np
from taam.domains import beer, other
from taam.preference.model import Prediction, Prior, Ratings, predict, weights
from taam.recommend.rank import MOODS, chance_better, drivers, rank
from taam.storage import db

FOLLOWUP_MINUTES = 120
FROM_MEMORY = "from-memory"
# Assumption, not measured: a rating recalled later carries twice the noise.
MEMORY_NOISE = 2.0


@dataclass
class Drink:
    name: str
    maker: str | None = None
    style: str | None = None
    abv: float | None = None
    domain: str = "beer"
    price: float | None = None


@dataclass
class Outcome:
    """How a drink went. Everything but the rating is optional.

    None means the question was never asked or answered; an empty list is an answer.
    """

    rating: float
    stood_out: list[str] | None = None
    too_much: list[str] | None = None
    another_now: str | None = None
    tags: list[str] = field(default_factory=list)
    notes: str | None = None
    from_memory: bool = False


@dataclass
class Lookup:
    """Facts about one beer, read from somewhere that can be named."""

    name: str
    style: str
    source: str                 # a page's URL, or "label"
    maker: str | None = None
    abv: float | None = None
    ibu: float | None = None
    flavours: list[str] = field(default_factory=list)


# docs/13: closed to us (DE-002), so its pages are not a source either.
REFUSED_SOURCES = ("untappd.com",)


def _checked_source(source: str) -> str:
    if source == "label":
        return source
    url = urlsplit(source)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError("source must be the page's full URL, or 'label' if read off the bottle")
    if any(url.hostname == h or url.hostname.endswith(f".{h}") for h in REFUSED_SOURCES):
        raise ValueError(f"{url.hostname} is not an allowed source (docs/13); use the brewery's"
                         " own site, a shop or an article")
    return source


def to_model(rating: float) -> float:
    return 1.0 + 0.4 * rating


def to_person(value: float) -> float:
    return (value - 1.0) / 0.4


def now() -> datetime:
    return datetime.now().astimezone()


def _stamp(when: datetime) -> str:
    return when.astimezone().isoformat(timespec="seconds")


def prior() -> Prior:
    p = beer.model()["prior"]
    return Prior(np.array(p["mean"]), np.array(p["cov"]), p["group_var"], p["item_var"],
                 p["noise_var"])


def _axes() -> list[str]:
    return beer.model()["features"]


class Taam:
    """One person's store. Opens a connection per operation: tools run in threads."""

    def __init__(self, db_path: pathlib.Path) -> None:
        self.db_path = db_path
        self.catalog = db_path.parent / "processed" / "catalog.db"

    def _open(self) -> sqlite3.Connection:
        return db.connect(self.db_path)

    # -- items -------------------------------------------------------------

    def describe(self, d: Drink) -> beer.Described:
        if d.domain == "beer":
            return beer.describe(d.name, d.maker, d.style, d.abv, self.catalog)
        return other.describe(d.name, d.domain, d.style, d.abv, len(_axes()))

    def _known(self, con: sqlite3.Connection, d: Drink) -> Drink:
        """The drink with facts from an earlier lookup, which beat a fresh guess."""
        found = db.same_name_item(con, d.name, d.maker)
        row = con.execute("SELECT maker, style, abv FROM item WHERE id = ? AND domain = ?"
                          " AND source = 'web'", (found, d.domain)).fetchone()
        if row is None:
            return d
        return replace(d, maker=d.maker or row["maker"], style=row["style"], abv=row["abv"] or d.abv)

    def save_beer(self, found: Lookup) -> dict:
        """Keep looked-up facts for good, so a beer is searched for once."""
        source = _checked_source(found.source)
        style = beer.resolve_style(found.style)
        if style is None:
            near = difflib.get_close_matches(found.style, beer.model()["styles"], n=4, cutoff=0.3)
            raise ValueError(f"unknown style {found.style!r}; closest known: {', '.join(near)}")
        if (facts := beer.local_facts(found.name, found.maker)) is not None:
            return {"name": facts["name"], "saved": False, "reason": "already in the built-in list",
                    "style": facts["style"], "abv": facts["abv"]}
        with self._open() as con:
            item = self._item(con, Drink(found.name, found.maker, found.style, found.abv))
            con.execute(
                "UPDATE item SET style = ?, abv = COALESCE(?, abv), ibu = COALESCE(?, ibu),"
                " description = COALESCE(?, description), source = 'web', source_id = ?,"
                " retrieved_at = ? WHERE id = ?",
                (found.style, found.abv, found.ibu, ", ".join(found.flavours) or None, source,
                 _stamp(now()), item))
        return {"name": found.name, "saved": True, "style": style, "abv": found.abv}

    def _item(self, con: sqlite3.Connection, d: Drink) -> int:
        """Find or create, filling in facts learned since. Never overwrites a known fact."""
        facts = beer.local_facts(d.name, d.maker) if d.domain == "beer" else None
        name, maker = (facts["name"], facts["maker"]) if facts else (d.name.strip(), d.maker)
        item = db.same_name_item(con, name, maker) or db.find_or_create_item(
            con, name, maker=maker, domain=d.domain, source="menu", retrieved_at=_stamp(now()))
        con.execute("UPDATE item SET maker = COALESCE(maker, ?), style = COALESCE(style, ?),"
                    " abv = COALESCE(abv, ?) WHERE id = ?",
                    (maker, (facts or {}).get("style") or d.style,
                     (facts or {}).get("abv") or d.abv, item))
        return item

    def _history(self, con: sqlite3.Connection, domain: str) -> tuple[Ratings, list[sqlite3.Row]]:
        rows = con.execute(
            """SELECT c.id, c.rating, c.at, c.notes, i.id AS item_id, i.name, i.maker, i.style, i.abv,
                      COALESCE(x.tags, '[]') AS tags
               FROM checkin c JOIN item i ON i.id = c.item_id
               LEFT JOIN checkin_context x ON x.checkin_id = c.id
               WHERE c.rating IS NOT NULL AND i.domain = ? ORDER BY c.at""", (domain,)).fetchall()
        seen = [self.describe(Drink(r["name"], r["maker"], r["style"], r["abv"], domain))
                for r in rows]
        x = np.array([s.x for s in seen]) if seen else np.empty((0, len(_axes())))
        noise = np.array([MEMORY_NOISE if FROM_MEMORY in json.loads(r["tags"]) else 1.0
                          for r in rows])
        y = np.array([to_model(r["rating"]) for r in rows])
        return Ratings(x, y, [s.group for s in seen], [str(r["item_id"]) for r in rows], noise), rows

    # -- recommending ------------------------------------------------------

    def recommend(self, drinks: Sequence[Drink], mood: str = "best",
                  occasion: str | None = None, replaces: int | None = None) -> dict:
        """Rank a menu, remember the ranking, and book a follow-up.

        `replaces` drops an earlier ranking of the same menu, made before a lookup.
        """
        if not drinks:
            raise ValueError("no drinks given: read the menu first and pass every line on it")
        if mood not in MOODS:
            raise ValueError(f"unknown mood {mood!r}; use one of {', '.join(MOODS)}")
        with self._open() as con:
            drinks = [self._known(con, d) for d in drinks]
        unknown = [d.name for d in drinks
                   if d.domain == "beer" and not d.style and self.describe(d).source == "neutral"]
        if unknown:
            # Scoring these would call them "average", which ranks a mystery above a known dud.
            listed = {d.name: beer.beers_by(d.name, d.maker) for d in drinks if d.name in unknown}
            hints = "".join(f" taam's own list from that brewery, in case {name} is one of them:"
                            f" {', '.join(known)}." for name, known in listed.items() if known)
            raise ValueError(f"no style known for: {', '.join(unknown)}.{hints} Call again with a style for"
                             " each: search the web for it and save_beer what you find, or pass"
                             " style='unknown' if nothing turns up")
        p = prior()
        with self._open() as con:
            if replaces is not None:
                self._drop(con, replaces)
            by_item: dict[int, Drink] = {}
            for d in drinks:
                by_item.setdefault(self._item(con, d), d)
            ids, menu = list(by_item), list(by_item.values())
            seen = [self.describe(d) for d in menu]
            x = np.array([s.x for s in seen])
            mean, sd = np.zeros(len(ids)), np.zeros(len(ids))
            theta = {}
            past: dict[str, list[sqlite3.Row]] = {}
            for domain in {d.domain for d in menu}:
                at = [i for i, d in enumerate(menu) if d.domain == domain]
                history, past[domain] = self._history(con, domain)
                got: Prediction = predict(p, history, x[at], [seen[i].group for i in at],
                                          [str(ids[i]) for i in at])
                mean[at], sd[at] = got.mean, got.sd
                theta[domain] = weights(p, history)[0]
            order = rank(list(mean), list(sd), [s.abv for s in seen], MOODS[mood])
            when = now()
            rec = con.execute(
                "INSERT INTO recommendation (at, mood, occasion, model, followup_due)"
                " VALUES (?,?,?,?,?)",
                (_stamp(when), mood, occasion, beer.model()["version"],
                 _stamp(when + timedelta(minutes=FOLLOWUP_MINUTES)))).lastrowid
            out = []
            for position, r in enumerate(order, 1):
                i, d, s = r.index, menu[r.index], seen[r.index]
                con.execute("INSERT INTO recommendation_item VALUES (?,?,?,?,?)",
                            (rec, ids[i], position, float(to_person(mean[i])), float(sd[i]) / 0.4))
                peers = x[[j for j, m in enumerate(menu) if m.domain == d.domain]]
                out.append(self._line(position, d, s, mean[i], sd[i], r.off_mood, ids[i],
                                      past[d.domain],
                                      drivers(theta[d.domain], s.x, peers.mean(axis=0), _axes())))
            lookups = {r["id"]: r for r in con.execute(
                "SELECT id, source_id, description FROM item WHERE source = 'web'")}
            for line, r in zip(out, order, strict=True):
                if (row := lookups.get(ids[r.index])) is not None:
                    line["looked_up_at"] = row["source_id"]
                    if row["description"]:
                        line["described_as"] = row["description"]
            result: dict = {
                "recommendation_id": rec, "mood": mood, "ranking": out,
                "ratings_learned_from": sum(len(v) for v in past.values()),
                "followup_due": _stamp(when + timedelta(minutes=FOLLOWUP_MINUTES)),
            }
            thin = [d.name for i, (d, s) in enumerate(zip(menu, seen, strict=True))
                    if d.domain == "beer" and not s.matched and ids[i] not in lookups
                    and (d.abv is None or s.style is None)]
            if thin:
                result["worth_looking_up"] = thin
                # first key, so it is read before there is a ranking to answer from
                result = {"next_step": (
                    f"Not ready to answer yet. Search the web for: {', '.join(thin)}. save_beer what a page states, then call"
                    f" recommend again with the same drinks and replaces={rec}. The other drinks are"
                    " known already; do not search for them. If nothing turns up, answer from this"
                    " ranking and say that beer could not be checked."), **result}
            if len(order) > 1:
                a, b = order[0].index, order[1].index
                result["chance_top_beats_second"] = round(
                    chance_better(mean[a], sd[a], mean[b], sd[b]), 2)
        result["overdue_followups"] = self.pending(overdue_only=True)
        return result

    def _line(self, position: int, d: Drink, s: beer.Described, mean: float, sd: float,
              off_mood: bool, item_id: int, past: list[sqlite3.Row],
              why: list[tuple[str, float]]) -> dict:
        same = [r for r in past if r["item_id"] == item_id]
        alike = [r for r in past if s.group and r["item_id"] != item_id and self.describe(
            Drink(r["name"], r["maker"], r["style"], r["abv"], d.domain)).group == s.group]
        line: dict = {
            "position": position, "name": d.name,
            "predicted_0_to_10": round(float(np.clip(to_person(mean), 0, 10)), 1),
            "plus_minus": round(float(sd) / 0.4, 1), "style_used": s.style, "abv": s.abv,
            "flavour_data": s.source,
            "moved_by": [f"{'+' if e > 0 else '-'} {axis}" for axis, e in why],
        }
        if s.community_n:
            line["crowd"] = f"{s.community:.2f}/5 from {s.community_n} reviews (pre-2012)"
        if s.matched:
            line["matched_as"] = s.matched
        if same:
            line["your_past_ratings"] = [
                {"rating": r["rating"], "when": r["at"][:10], "notes": r["notes"]} for r in same]
        if alike:
            line["your_same_style"] = [
                {"name": r["name"], "rating": r["rating"], "notes": r["notes"]} for r in alike[-5:]]
        if off_mood:
            line["outside_requested_strength"] = True
        if d.price is not None:
            line["price"] = d.price
        return line

    # -- following up ------------------------------------------------------

    def choose(self, recommendation_id: int, name: str,
               ask_in_minutes: int = FOLLOWUP_MINUTES) -> dict:
        """Record what was actually ordered, which need not be the top pick or on the list."""
        with self._open() as con:
            rec = self._recommendation(con, recommendation_id)
            item = self._from_menu(con, rec["id"], name) or self._item(con, Drink(name))
            due = _stamp(now() + timedelta(minutes=ask_in_minutes))
            con.execute("UPDATE recommendation SET chosen_item = ?, followup_due = ? WHERE id = ?",
                        (item, due, rec["id"]))
            chosen = con.execute("SELECT name FROM item WHERE id = ?", (item,)).fetchone()["name"]
        return {"recommendation_id": recommendation_id, "chosen": chosen, "followup_due": due}

    def pending(self, overdue_only: bool = False) -> list[dict]:
        """Recommendations whose outcome is still unknown, oldest first."""
        with self._open() as con:
            rows = con.execute(
                """SELECT r.id, r.at, r.followup_due, i.name AS chosen FROM recommendation r
                   LEFT JOIN item i ON i.id = r.chosen_item
                   WHERE r.status = 'open' ORDER BY r.at""").fetchall()
            out = []
            for r in rows:
                overdue = datetime.fromisoformat(r["followup_due"]) <= now()
                if overdue_only and not overdue:
                    continue
                offered = [i["name"] for i in con.execute(
                    """SELECT i.name FROM recommendation_item x JOIN item i ON i.id = x.item_id
                       WHERE x.recommendation_id = ? ORDER BY x.position LIMIT 4""", (r["id"],))]
                out.append({"recommendation_id": r["id"], "recommended_at": r["at"],
                            "due": r["followup_due"], "overdue": overdue,
                            "chosen": r["chosen"], "top_offered": offered})
        return out

    def _drop(self, con: sqlite3.Connection, rec_id: int) -> None:
        rec = self._recommendation(con, rec_id)
        if rec["status"] != "open" or rec["chosen_item"] is not None:
            raise ValueError(f"recommendation #{rec_id} was already acted on; rank again without"
                             " `replaces`")
        con.execute("DELETE FROM recommendation_item WHERE recommendation_id = ?", (rec_id,))
        con.execute("DELETE FROM recommendation WHERE id = ?", (rec_id,))

    def dismiss(self, recommendation_id: int) -> dict:
        with self._open() as con:
            rec = self._recommendation(con, recommendation_id)
            con.execute("UPDATE recommendation SET status = 'dismissed' WHERE id = ?", (rec["id"],))
        return {"recommendation_id": recommendation_id, "status": "dismissed"}

    def _recommendation(self, con: sqlite3.Connection, rec_id: int) -> sqlite3.Row:
        row = con.execute("SELECT * FROM recommendation WHERE id = ?", (rec_id,)).fetchone()
        if row is None:
            raise ValueError(f"no recommendation #{rec_id}; pending_followups lists the open ones")
        return row

    def _from_menu(self, con: sqlite3.Connection, rec_id: int, name: str) -> int | None:
        """The item on that menu the user means, so 'Goldstar' finds its own row."""
        facts = beer.local_facts(name)
        wanted = beer.normalise(facts["name"] if facts else name)
        rows = con.execute(
            """SELECT i.id, i.name FROM recommendation_item x JOIN item i ON i.id = x.item_id
               WHERE x.recommendation_id = ?""", (rec_id,)).fetchall()
        exact = [r["id"] for r in rows if beer.normalise(r["name"]) == wanted]
        partial = [r["id"] for r in rows
                   if set(wanted.split()) and set(wanted.split()) <= set(beer.normalise(r["name"]).split())]
        hits = exact or partial
        return int(hits[0]) if len(hits) == 1 else None

    # -- learning ----------------------------------------------------------

    def log(self, drink: Drink, outcome: Outcome, recommendation_id: int | None = None,
            when: datetime | None = None) -> dict:
        """Store a rating. The next recommendation already uses it."""
        if not 0 <= outcome.rating <= 10:
            raise ValueError("rating must be between 0 and 10")
        before = self.expected(drink)
        with self._open() as con:
            item = None
            if recommendation_id is not None:
                self._recommendation(con, recommendation_id)
                item = self._from_menu(con, recommendation_id, drink.name)
            item = item or self._item(con, drink)
            tags = [*outcome.tags, *([FROM_MEMORY] if outcome.from_memory else [])]
            con.commit()        # add_checkin runs its own transaction
            checkin = db.add_checkin(
                con, item, outcome.rating,
                [(question, 1, answer) for question, answer in (
                    ("stood_out", outcome.stood_out), ("too_much", outcome.too_much),
                    ("another_now", outcome.another_now)) if answer is not None],
                tags, outcome.notes, at=when or now())
            if recommendation_id is not None:
                con.execute("UPDATE recommendation SET status = 'done', checkin_id = ?,"
                            " chosen_item = ? WHERE id = ?", (checkin, item, recommendation_id))
            total = con.execute("SELECT COUNT(*) FROM checkin WHERE rating IS NOT NULL").fetchone()[0]
        return {"checkin_id": checkin, "rating": outcome.rating,
                "taam_had_expected": before, "ratings_so_far": total}

    def expected(self, drink: Drink) -> float:
        """Prediction before the rating is known. Show it after they rate, never before."""
        with self._open() as con:
            drink = self._known(con, drink)
            s = self.describe(drink)
            history, _ = self._history(con, drink.domain)
            item = db.same_name_item(con, drink.name, drink.maker)
        got = predict(prior(), history, s.x[None, :], [s.group], [str(item or "")])
        return round(float(np.clip(to_person(got.mean[0]), 0, 10)), 1)

    def amend(self, checkin_id: int, rating: float | None = None, notes: str | None = None,
              delete: bool = False) -> dict:
        """Fix or remove one logged drink."""
        if rating is not None and not 0 <= rating <= 10:
            raise ValueError("rating must be between 0 and 10")
        with self._open() as con:
            if con.execute("SELECT 1 FROM checkin WHERE id = ?", (checkin_id,)).fetchone() is None:
                raise ValueError(f"no logged drink #{checkin_id}; drink_history lists them")
            if delete:
                con.execute("UPDATE recommendation SET checkin_id = NULL WHERE checkin_id = ?",
                            (checkin_id,))
                for table in ("checkin_answer", "checkin_context"):
                    con.execute(f"DELETE FROM {table} WHERE checkin_id = ?", (checkin_id,))
                con.execute("DELETE FROM checkin WHERE id = ?", (checkin_id,))
                return {"checkin_id": checkin_id, "deleted": True}
            con.execute("UPDATE checkin SET rating = COALESCE(?, rating), notes = COALESCE(?, notes)"
                        " WHERE id = ?", (rating, notes, checkin_id))
        return {"checkin_id": checkin_id, "updated": True}

    def history(self, search: str = "", limit: int = 20) -> list[dict]:
        with self._open() as con:
            rows = con.execute(
                """SELECT c.id, c.at, c.rating, c.notes, i.name, i.maker, i.style, i.domain,
                          x.tags FROM checkin c JOIN item i ON i.id = c.item_id
                   LEFT JOIN checkin_context x ON x.checkin_id = c.id
                   WHERE i.name LIKE ?1 OR i.maker LIKE ?1 OR i.style LIKE ?1 OR c.notes LIKE ?1
                   ORDER BY c.at DESC LIMIT ?2""", (f"%{search}%", limit)).fetchall()
            answers = {r["id"]: {a["question_id"]: json.loads(a["answer"]) for a in con.execute(
                "SELECT question_id, answer FROM checkin_answer WHERE checkin_id = ?", (r["id"],))}
                for r in rows}
        return [{"checkin_id": r["id"], "when": r["at"][:16], "name": r["name"], "maker": r["maker"],
                 "style": r["style"], "domain": r["domain"], "rating": r["rating"],
                 "notes": r["notes"], "tags": json.loads(r["tags"] or "[]"),
                 **answers[r["id"]]} for r in rows]

    def palate(self) -> dict:
        """The learned weights, in words, saying 'no signal yet' where there is none."""
        p = prior()
        with self._open() as con:
            history, rows = self._history(con, "beer")
        mean, cov = weights(p, history)
        axes = []
        for i, axis in enumerate(_axes()):
            if i == 0:
                continue
            sd = float(np.sqrt(cov[i, i]))
            shift = float(mean[i] - p.mean[i])
            z = shift / sd
            learned = 1 - sd / float(np.sqrt(p.cov[i, i]))
            verdict = ("no signal yet" if learned < 0.05 or abs(z) < 0.5 else
                       f"{'leaning' if abs(z) < 1.5 else 'clearly'} {'more' if z > 0 else 'less'}"
                       " than most people")
            axes.append({"axis": axis, "verdict": verdict, "effect_0_to_10": round(shift / 0.4, 2),
                         "plus_minus": round(sd / 0.4, 2)})
        styles: dict[str, list[float]] = {}
        for r, group in zip(rows, history.groups, strict=True):
            styles.setdefault(group or "unknown style", []).append(r["rating"])
        return {
            "beer_ratings": len(rows),
            "axes": sorted(axes, key=lambda a: -abs(a["effect_0_to_10"])),
            "axes_note": "effect of one standard deviation more of that flavour, against the"
                         " average reviewer; 'community' is how much the crowd's score sways them",
            "styles": sorted(({"style": s, "average": round(sum(v) / len(v), 1), "count": len(v)}
                              for s, v in styles.items()), key=lambda s: -float(str(s["average"]))),
            "followed_recommendations": self.scorecard(),
        }

    def scorecard(self) -> dict:
        """Is it any good? Predictions made before drinking against the ratings that followed."""
        with self._open() as con:
            rows = con.execute(
                """SELECT x.predicted, x.sd, c.rating FROM recommendation r
                   JOIN checkin c ON c.id = r.checkin_id
                   JOIN recommendation_item x ON x.recommendation_id = r.id AND x.item_id = c.item_id
                   """).fetchall()
        if not rows:
            return {"count": 0}
        gaps = [abs(r["predicted"] - r["rating"]) for r in rows]
        return {"count": len(rows), "mean_miss": round(sum(gaps) / len(gaps), 2),
                "average_rating": round(sum(r["rating"] for r in rows) / len(rows), 1)}
