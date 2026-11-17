"""The MCP outbox example, driven through a real MCP client session (in memory, no network)."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("mcp")
import anyio  # noqa: E402  (installed with mcp)
from mcp.client import Client  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "mcp_outbox_server", Path(__file__).resolve().parents[1] / "examples" / "mcp_outbox_server.py")
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)


def text(result) -> str:
    return " ".join(c.text for c in result.content if getattr(c, "text", None))


def test_agent_cannot_send_until_a_person_approves_that_exact_email(tmp_path):
    email = {"to": "ana@example.com", "subject": "Hello", "body": "Hi Ana, here is the plan."}

    async def run():
        async with Client(ex.build_server(tmp_path)) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert set(tools) == {"send_email", "outbox"}          # no approve tool for the agent
            assert tools["send_email"].annotations.destructive_hint is True
            assert tools["outbox"].annotations.read_only_hint is True

            first = text(await client.call_tool("send_email", email))
            assert first.startswith("Not sent")
            digest = first.split("(id ")[1].split(")")[0]
            assert text(await client.call_tool("outbox", {})) in ("", "[]")

            # A person approves from another process: a separate Approvals object on the same file.
            ex.approvals_for(tmp_path).grant(digest, "owner", "recipient and copy checked")

            assert text(await client.call_tool("send_email", email)) == "sent to ana@example.com"
            # Single use: the same email again needs a new approval.
            assert text(await client.call_tool("send_email", email)).startswith("Not sent")
            # An edited body is a different email with a different id.
            edited = text(await client.call_tool("send_email", {**email, "body": "Hi Ana, 20% off today."}))
            assert edited.startswith("Not sent") and digest not in edited

    anyio.run(run)
    sent = (tmp_path / "outbox.jsonl").read_text().splitlines()
    assert len(sent) == 1
    pending = ex.approvals_for(tmp_path).waiting()
    assert len(pending) == 2                                       # the resend and the edited one wait for a person


def test_cli_lists_and_approves(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GUARDRAILS_HOME", str(tmp_path))
    r = ex.approvals_for(tmp_path).request("send_email", "bo@example.com", {"subject": "Hi", "body": "Hello Bo"})
    ex.main(["pending"])
    assert r.digest in capsys.readouterr().out
    with pytest.raises(ValueError):
        ex.main(["approve", r.digest, "ok"])                       # a reason is required
    ex.main(["approve", r.digest, "copy checked, fine to send"])
    assert ex.approvals_for(tmp_path).waiting() == []
