"""MCP server: an email tool that an AI agent can call but only a person can approve.

Any MCP client (Claude Code, Claude Desktop, Cursor, ...) sees two tools:

- `send_email(to, subject, body)`: goes through GuardedTool as an EXTERNAL action. Without an approval for that exact
  recipient, subject and body, nothing is sent; the request is queued and the agent is told it is waiting.
- `outbox()`: read-only list of what was sent.

There is no approve tool. Approval happens outside the agent's reach, in a terminal:

    python examples/mcp_outbox_server.py pending
    python examples/mcp_outbox_server.py approve <digest> "checked the recipient and the copy"
    python examples/mcp_outbox_server.py decline <digest>
    python examples/mcp_outbox_server.py reset "reviewed the outbox, the sends were intended"

Nothing really leaves the machine: "sent" emails are appended to a local outbox file. Each send books a worst-case
fee in the spend ledger (cap 1.00), and a kill rule stops the tool after 10 sends, because an agent sending that many
in one go is more likely looping than working. The switch state lives in a file, so restarting the server does not
clear it: only `reset` (with a written reason) re-arms it and starts the count again.

Run it:   pip install -e ".[mcp]"
          python examples/mcp_outbox_server.py serve            (stdio transport)
Claude Code:  claude mcp add outbox -- python /abs/path/examples/mcp_outbox_server.py serve
State lives in $GUARDRAILS_HOME (default ~/.agent-guardrails-demo).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from guardrails import (ApprovalRequired, Approvals, AuditLog, BudgetExceeded, GuardedTool, KillRule, KillSwitch, Risk,
                        SpendLedger, Tripped)

WORST_CASE_FEE = 0.05   # what one send could cost at most with the (fake) email provider
ACTUAL_FEE = 0.01


def home() -> Path:
    return Path(os.environ.get("GUARDRAILS_HOME", Path.home() / ".agent-guardrails-demo"))


def approvals_for(h: Path) -> Approvals:
    return Approvals(ttl_seconds=3600, path=h / "approvals.json")


def kill_switch_for(h: Path) -> KillSwitch:
    return KillSwitch([KillRule("burst", lambda m: m.get("calls", 0) >= 10, "10 sends since the last reset")],
                      path=h / "killswitch.json")


def build_server(h: Path):
    """Returns the MCP server. Kept separate from main() so tests can talk to it in memory."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    h.mkdir(parents=True, exist_ok=True)
    outbox_file = h / "outbox.jsonl"

    def deliver(to: str, subject: str, body: str):
        with open(outbox_file, "a") as fh:
            fh.write(json.dumps({"at": time.time(), "to": to, "subject": subject, "body": body}) + "\n")
        return f"sent to {to}", ACTUAL_FEE

    send = GuardedTool(
        "send_email", deliver, Risk.EXTERNAL, WORST_CASE_FEE,
        ledger=SpendLedger(h / "ledger.json", cap=1.0, per_call_cap=WORST_CASE_FEE),
        approvals=approvals_for(h),
        audit=AuditLog(h / "audit.jsonl"),
        kill=kill_switch_for(h),
    )

    server = MCPServer("outbox", instructions=(
        "send_email only sends after a person approves that exact email outside this chat. If it says the email is "
        "waiting for approval, tell the user and stop; do not resend with small changes to get around it."))

    @server.tool(annotations=ToolAnnotations(destructive_hint=True, open_world_hint=True, idempotent_hint=False))
    def send_email(to: str, subject: str, body: str) -> str:
        """Send an email. Sends only if a person has approved this exact recipient, subject and body."""
        try:
            return send(to, subject=subject, body=body)
        except ApprovalRequired as e:
            return (f"Not sent. Waiting for a person to approve this exact email (id {e.request.digest}). "
                    "Any change to the recipient, subject or body needs a new approval.")
        except (BudgetExceeded, Tripped) as e:
            return f"Not sent. Stopped by a guardrail: {e}"

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def outbox() -> list[dict]:
        """List the emails that were sent."""
        if not outbox_file.exists():
            return []
        return [json.loads(line) for line in outbox_file.read_text().splitlines() if line.strip()]

    return server


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="run the MCP server on stdio")
    sub.add_parser("pending", help="list emails waiting for approval")
    a = sub.add_parser("approve", help="approve one exact email")
    a.add_argument("digest")
    a.add_argument("reason", help="why it is OK to send (at least 8 characters)")
    d = sub.add_parser("decline", help="drop a waiting email")
    d.add_argument("digest")
    rs = sub.add_parser("reset", help="re-arm a tripped kill switch and start the send count again")
    rs.add_argument("reason", help="why it is safe to continue (at least 8 characters)")
    args = ap.parse_args(argv)
    h = home()

    if args.cmd == "serve":
        build_server(h).run("stdio")
    elif args.cmd == "pending":
        waiting = approvals_for(h).waiting()
        for r in waiting:
            print(f"[{r.digest}] to {r.target}\n  subject: {r.payload.get('subject')}\n  body: {r.payload.get('body')}\n")
        print(f"{len(waiting)} waiting")
        tripped = kill_switch_for(h).status()
        if tripped:
            print(f"kill switch TRIPPED ({tripped}): send_email refuses until `reset`")
    elif args.cmd == "approve":
        approvals_for(h).grant(args.digest, os.environ.get("USER", "owner"), args.reason)
        print(f"approved {args.digest} for one send within the hour")
    elif args.cmd == "decline":
        r = approvals_for(h).decline(args.digest)
        print(f"declined {args.digest} (to {r.target})")
    elif args.cmd == "reset":
        who = os.environ.get("USER", "owner")
        note = kill_switch_for(h).reset(who, args.reason, clear_metrics=True)
        AuditLog(h / "audit.jsonl").write("kill_switch_reset", by=who, reason=args.reason.strip())
        print(note)


if __name__ == "__main__":
    sys.exit(main())
