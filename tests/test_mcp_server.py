"""The server as Claude sees it: a real client, a real subprocess, stdio."""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
from typing import Any

from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent

TOOLS = {"recommend", "choose", "log_drink", "pending_followups", "dismiss_followup", "palate",
         "drink_history", "amend_drink", "save_beer"}


def _text(result: CallToolResult) -> str:
    block = result.content[0]
    assert isinstance(block, TextContent)
    return block.text


async def _conversation(db_path: pathlib.Path) -> None:
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "taam.mcp_server", "--db", str(db_path)])

    async with Client(stdio_client(params)) as client:
        async def call(tool: str, **args: Any) -> Any:
            result = await client.call_tool(tool, args)
            assert not result.is_error, result.content
            return json.loads(_text(result))

        assert {t.name for t in (await client.list_tools()).tools} == TOOLS

        menu = [{"name": "גולדסטאר"}, {"name": "Tap 2", "style": "hazy IPA", "abv": 6.5}]
        rec = await call("recommend", drinks=menu, occasion="burger")
        assert len(rec["ranking"]) == 2
        due = await call("choose", recommendation_id=rec["recommendation_id"], name="Goldstar")
        assert due["chosen"] == "Goldstar"
        logged = await call("log_drink", drink={"name": "Goldstar"}, rating=7.5,
                            recommendation_id=rec["recommendation_id"], another_now="yes")
        assert logged["ratings_so_far"] == 1
        assert (await call("palate"))["followed_recommendations"]["count"] == 1

        refused = await client.call_tool("recommend", {"drinks": [{"name": "Mystery"}]})
        saved = await call("save_beer", name="Mystery", style="saison", source="label", abv=6)
        assert saved["saved"]
        assert not (await client.call_tool("recommend", {"drinks": [{"name": "Mystery"}]})).is_error
        assert refused.is_error and "no style known" in _text(refused)


def test_whole_loop_over_stdio(tmp_path: pathlib.Path) -> None:
    asyncio.run(_conversation(tmp_path / "taam.db"))
