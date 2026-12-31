# 15 — The MCP server

`taam-mcp` lets Claude recommend from a menu, ask later how it was, and learn
from the answer. Claude does the seeing and talking; taam does the remembering
and the arithmetic.

```
menu photo ─► Claude reads it ─► recommend ─► pick + runner-up
                                     │
                 "I'm having the …" ─► choose ─► Claude schedules a message
                                                        │  ~2 h later
                       next ranking ◄─ log_drink ◄─ "how was it, 0–10?"
```

| Tool | For |
|---|---|
| `recommend` | rank a whole menu; moods `best` `safe` `explore` `light` `strong` |
| `choose` | record the order and set the follow-up time |
| `log_drink` | a rating, plus optional answers; also for remembered beers |
| `pending_followups`, `dismiss_followup` | outcomes not logged yet |
| `palate` | what was learned, and how past predictions held up |
| `drink_history`, `amend_drink` | look up, correct, delete |

## Install

The database is the same file `scripts/checkin.py` uses.

```bash
uv tool install git+https://github.com/NavehBrenner/taam
taam-mcp --db ~/projects/taam/data/taam.db      # speaks MCP on stdio
```

In Claude Desktop: Settings › Desktop app › Manage (next to Extensions) › Local
MCP servers › Edit config, then quit and reopen the app. From Windows into WSL:

```json
"taam": {
  "command": "wsl.exe",
  "args": ["-d", "Ubuntu", "--exec", "/home/YOU/.local/bin/taam-mcp",
           "--db", "/home/YOU/projects/taam/data/taam.db"]
}
```

The per-beer catalog is optional and lives next to the database, in
`processed/catalog.db`; `docs/05-data-sources.md` says how to build it.

## Limits

- **The PC has to be on with Claude Desktop open**, including when asking from a
  phone. Hosting it elsewhere is open under D-012.
- **An MCP server cannot start a conversation.** The timely "how was it?" comes
  from Claude scheduling a message to the chat. If the client cannot, the
  follow-up surfaces as `overdue_followups` on the next `recommend`.
- **Beers from after 2012 have no community score**, and most Israeli craft beers
  have no profile. Those are ranked as their style plus ABV, and marked
  `style-average`.
- **Only beer has a flavour model.** Other drinks learn from his own ratings per
  drink and per style; whisky is NVB-89.
- **Style and ABV may come from Claude's reading or knowledge**, not a measured
  source. The instructions say to leave out what it does not reliably know.
