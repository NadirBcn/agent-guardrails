# agent-guardrails

Small, dependency-free guardrails for LLM agents that act in the real world: spend money, send messages, launch
campaigns. Four pieces, each with tests:

| Piece | What it guarantees |
|---|---|
| `Approvals` | An external action runs only with an approval for that **exact** action, target and payload. Approvals expire and are consumed on first use, so "approve this email" does not approve an edited email or a second send. Optional file storage lets a person approve from a separate process the agent cannot reach. |
| `SpendLedger` | **Reserve-then-settle.** The worst-case cost is booked before a paid call and settled to the real cost after. A crash between the two leaves the reservation in place, so failures can never let spend escape the cap. A call that was sent but has an unknown cost cannot be released or blindly retried. |
| `KillSwitch` | Stop rules written before launch ("35 euros spent with zero sales"). Once tripped, every guarded tool refuses until a human resets it with a written reason. Optional file storage keeps a tripped switch tripped across restarts. |
| `AuditLog` | Append-only, hash-chained JSONL, locked on every write. `verify()` catches a line that was edited, inserted or deleted without rebuilding the rest of the chain. Someone who can rewrite the whole file could rebuild it or cut off the newest lines, so keep a recent hash where the agent cannot write and pass it as `verify(head=...)`: rebuilding or cutting the chain at or before that line then fails too. |

`GuardedTool` wires them together: wrap any tool function, declare its risk (`READ`, `SPEND`, `EXTERNAL`) and its
worst-case cost, and the agent can only reach it through the checks.

Reference implementation of approval, spend-cap, and kill-switch patterns for tool-using LLM agents. The demo uses a
fake ad platform; nothing here talks to a real API.

## Demo

```bash
pip install -e ".[dev]"
python examples/demo_ads_agent.py
pytest -q
```

The demo agent tries to launch three ad variants. The owner approves two and declines the third, which never launches.
The two live campaigns spend hourly against a 50 euro cap until the pre-written kill rule fires (35 euros with no sales).
The rule is checked after each call, so it can overshoot by one call: in the demo it stops at 38.25, and the per-call
cap bounds that overshoot. If you need a hard ceiling, that is the ledger's job, not the kill rule's.

## MCP server example

`examples/mcp_outbox_server.py` puts the guardrails behind an MCP server, so any MCP client (Claude Code, Claude Desktop,
Cursor) can use them. The agent gets two tools, `send_email` and `outbox`, and no way to approve anything: a send waits
until a person approves that exact email from a terminal.

```bash
pip install -e ".[mcp]"
claude mcp add outbox -- python "$PWD/examples/mcp_outbox_server.py" serve
# ask the agent to send an email, then in a terminal:
python examples/mcp_outbox_server.py pending
python examples/mcp_outbox_server.py approve <id> "checked the recipient and the copy"
```

The server and the approver share one approvals file (`Approvals(path=...)`), locked on every read and write. An
approval covers one send; the same email again, or an edited one, goes back in the queue. A kill rule stops the tool
after 10 sends (checked after each send, so parallel calls can each overshoot by one; the ledger cap is the hard
limit). Its state is kept in a file too (`KillSwitch(path=...)`), so restarting the server does not clear it;
only `python examples/mcp_outbox_server.py reset "<reason>"` does. Nothing really leaves the machine: sends land in a
local outbox file. `tests/test_mcp_outbox.py` drives the server through a real MCP client session.

## Design notes

- **Gate only what leaves the building.** Reads and reversible internal work run freely; approvals are for sends,
  spend, posts, purchases and deletions. Gating everything trains people to click "approve" without reading.
- **Worst case first.** Providers sometimes accept a request and then time out. Treating that as "unknown, reserved at
  worst case" is what keeps a retry loop from double-spending.
- **Stop rules are decided before the data arrives.** Deciding them afterwards is how a losing test keeps running "one
  more day".

MIT licence.
