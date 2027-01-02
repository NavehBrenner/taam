"""MCP surface: the tools Claude uses. All thinking lives in `taam.service`.

    taam-mcp                       # stdio; database from $TAAM_DB
    taam-mcp --db /path/taam.db
"""

from __future__ import annotations

import argparse
import functools
import os
import pathlib
from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from taam.service import FOLLOWUP_MINUTES, Drink, Lookup, Outcome, Taam
from taam.storage import db

INSTRUCTIONS = """\
taam learns one person's taste in drinks (beer first) and ranks menus for them.

Recommending. When they send a menu (photo or text) or ask what to drink:
1. Read EVERY drink on the menu yourself and call `recommend` once with all of them. Names in
   Latin letters where a usual spelling exists (גולדסטאר -> Goldstar), plus brewery, style and ABV
   when printed or when you reliably know them. Leave a field out rather than guess it. Do this
   BEFORE any web search: taam already knows some 200 local beers and 22,000 others.
2. Answer in two or three sentences: the pick, why, and one runner-up. `predicted_0_to_10` is an
   estimate; if `chance_top_beats_second` is below about 0.6, say it is close to a coin toss.
   Your own knowledge may break near-ties or explain a beer, but say when you overrule the ranking.
   `flavour_data` "style-average" means taam only knows the style, not that specific beer.
   Drinks other than beer have no flavour model yet: lean on their own past ratings and notes.
3. When they say what they ordered, call `choose`.

Looking beers up. taam cannot search the web; you can. Search only for what `recommend` asks for:
a beer it refuses for having no style, or one under `worth_looking_up`. Then search the web for those beers (all at once, one search each,
at most about six: the likeliest picks first), then `save_beer` what a page actually says. If a
ranking already exists, call `recommend` again with `replaces` set to its id. Each beer is only
ever looked up once. Prefer the brewery's own site, then an Israeli shop or an article; never
Untappd. Save only what the page states: no ABV from memory, no invented flavours, and for
`flavours` a few single words, not its sentences. Being at a bar is the normal case, not a reason
to skip this: a search takes seconds. If nothing turns up, say so rather than guess.

Following up — this is how taam learns, so do not skip it. Right after recommending or choosing,
schedule a message to this conversation for `followup_due` if you have a tool that can (for
example send_later), saying: ask how the drink was, then call `log_drink` with the
recommendation_id. If you cannot schedule, say so and ask them to come back and tell you.
Whenever a result has `overdue_followups`, ask about those too, briefly.

Logging. Ask for a rating from 0 to 10, what stood out, and whether anything was too much; one
short message, and only the rating is required. Never suggest a number or reveal the prediction
before they rate: it biases the answer. `taam_had_expected` is fine to mention afterwards.
Only log ratings they actually gave. The ranking learns from the number; the words are kept
as notes for you to read back, so do not promise that a described flavour changed the model. For drinks they remember from before, set from_memory.
With few ratings, offer once to log five or so beers they already know well.
"""


class MenuDrink(BaseModel):
    name: str = Field(description="Drink name, in Latin letters where a usual spelling exists")
    maker: str | None = Field(None, description="Brewery, distillery or winery")
    style: str | None = Field(None, description="e.g. 'hazy IPA', 'hefeweizen', 'Islay single malt'")
    abv: float | None = Field(None, ge=0, le=80, description="Percent alcohol; omit if unsure")
    domain: Literal["beer", "whisky", "wine", "cider", "cocktail", "spirit", "other"] = "beer"
    price: float | None = Field(None, description="As printed; not used in the ranking")

    def to_drink(self) -> Drink:
        return Drink(**self.model_dump())


RecommendationId = Annotated[int, Field(description="From `recommend` or `pending_followups`")]


def explained[**P, R](tool: Callable[P, R]) -> Callable[P, R]:
    """Let Claude read the service's messages; the SDK hides any other exception's text."""
    @functools.wraps(tool)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return tool(*args, **kwargs)
        except ValueError as e:
            raise ToolError(str(e)) from e
    return wrapped


def build(taam: Taam) -> MCPServer:
    """Wire the tools to one person's store."""
    server = MCPServer("taam", instructions=INSTRUCTIONS)

    @server.tool()
    @explained
    def recommend(
        drinks: Annotated[list[MenuDrink], Field(description="Every drink on the menu", min_length=1)],
        mood: Annotated[Literal["best", "safe", "explore", "light", "strong"], Field(
            description="best: highest expected; safe: avoid unknowns; explore: something new;"
                        " light: up to 5%; strong: from 7%")] = "best",
        occasion: Annotated[str | None, Field(description="Free text, e.g. 'burger, hot day'")] = None,
        replaces: Annotated[int | None, Field(
            description="Id of the ranking of this same menu made before a lookup")] = None,
    ) -> dict:
        """Rank a drinks menu for this person and book a follow-up on how it was."""
        return taam.recommend([d.to_drink() for d in drinks], mood, occasion, replaces)

    @server.tool()
    @explained
    def save_beer(
        name: Annotated[str, Field(description="Spelled as you will pass it to `recommend`")],
        style: Annotated[str, Field(description="As the page says, e.g. 'West Coast IPA'")],
        source: Annotated[str, Field(description="URL of the page, or 'label'")],
        maker: Annotated[str | None, Field(description="Brewery")] = None,
        abv: Annotated[float | None, Field(ge=0, le=25, description="Only if the page states it")] = None,
        ibu: Annotated[float | None, Field(ge=0, le=200)] = None,
        flavours: Annotated[list[Annotated[str, Field(max_length=25)]] | None, Field(
            max_length=8, description="Single words, e.g. citrus, roasty. Kept as a note, not ranked")] = None,
    ) -> dict:
        """Permanently save facts about a beer you looked up on the web."""
        return taam.save_beer(Lookup(name, style, source, maker, abv, ibu, flavours or []))

    @server.tool()
    @explained
    def choose(
        recommendation_id: RecommendationId,
        name: Annotated[str, Field(description="What they ordered, even if it was not the top pick")],
        ask_in_minutes: Annotated[int, Field(ge=1, le=60 * 24 * 7)] = FOLLOWUP_MINUTES,
    ) -> dict:
        """Record what they ordered. Then schedule a message for `followup_due` to ask how it was."""
        return taam.choose(recommendation_id, name, ask_in_minutes)

    @server.tool()
    @explained
    def log_drink(
        drink: MenuDrink,
        rating: Annotated[float, Field(ge=0, le=10, description="The number they gave")],
        recommendation_id: Annotated[int | None, Field(
            description="Closes that follow-up; omit for a drink taam did not recommend")] = None,
        stood_out: Annotated[list[str] | None, Field(description="e.g. bitter, fruity, roasty")] = None,
        too_much: Annotated[list[str] | None, Field(description="Same words; [] if they said nothing was, omit if it never came up")] = None,
        another_now: Annotated[Literal["yes", "no", "one was enough"] | None, Field(
            description="Would they have another right now?")] = None,
        tags: Annotated[list[str] | None, Field(
            description="Context: with-food, friends, alone, outdoors, bar, home, hot-day")] = None,
        notes: Annotated[str | None, Field(description="Their own words")] = None,
        from_memory: Annotated[bool, Field(description="Recalled from the past, so noisier")] = False,
        drunk_at: Annotated[datetime | None, Field(description="ISO time, if not just now")] = None,
    ) -> dict:
        """Save how a drink was. This is what taam learns from; it takes effect immediately."""
        outcome = Outcome(rating, stood_out, too_much, another_now, tags or [], notes,
                          from_memory)
        return taam.log(drink.to_drink(), outcome, recommendation_id, drunk_at)

    @server.tool()
    @explained
    def pending_followups() -> list[dict]:
        """Recommendations whose outcome was never logged. Ask about the overdue ones."""
        return taam.pending()

    @server.tool()
    @explained
    def dismiss_followup(recommendation_id: RecommendationId) -> dict:
        """Close a follow-up with nothing to log (they did not drink it, or do not remember)."""
        return taam.dismiss(recommendation_id)

    @server.tool()
    @explained
    def palate() -> dict:
        """What taam has learned about their taste, and how well its predictions have held up."""
        return taam.palate()

    @server.tool()
    @explained
    def drink_history(
        search: Annotated[str, Field(description="Name, brewery, style or notes; empty for all")] = "",
        limit: Annotated[int, Field(ge=1, le=200)] = 20,
    ) -> list[dict]:
        """Past drinks with ratings and notes, newest first."""
        return taam.history(search, limit)

    @server.tool()
    @explained
    def amend_drink(
        checkin_id: Annotated[int, Field(description="From `drink_history` or `log_drink`")],
        rating: Annotated[float | None, Field(ge=0, le=10)] = None,
        notes: str | None = None,
        delete: Annotated[bool, Field(description="Permanently remove this entry")] = False,
    ) -> dict:
        """Correct or delete one logged drink, when they ask for it."""
        return taam.amend(checkin_id, rating, notes, delete)

    return server


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", type=pathlib.Path, default=os.environ.get("TAAM_DB") or db.DEFAULT_PATH)
    build(Taam(pathlib.Path(p.parse_args().db).expanduser())).run()


if __name__ == "__main__":
    main()
