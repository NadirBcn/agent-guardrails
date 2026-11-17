"""File-backed approvals: the agent's process and the approver's process share one JSON file."""
import pytest

from guardrails import ApprovalRequired, Approvals


def test_approval_granted_in_another_process_is_seen_and_used_once(tmp_path):
    agent = Approvals(path=tmp_path / "approvals.json")
    person = Approvals(path=tmp_path / "approvals.json")   # stands in for a separate process
    with pytest.raises(ApprovalRequired) as e:
        agent.consume("send_email", "ana@example.com", {"body": "Hello Ana"})
    assert [r.digest for r in person.waiting()] == [e.value.request.digest]
    person.grant(e.value.request.digest, "owner", "copy checked and approved")
    assert agent.consume("send_email", "ana@example.com", {"body": "Hello Ana"})[0] == "owner"
    with pytest.raises(ApprovalRequired):
        agent.consume("send_email", "ana@example.com", {"body": "Hello Ana"})


def test_file_approvals_expire_and_can_be_declined(tmp_path):
    now = [1000.0]
    a = Approvals(ttl_seconds=60, clock=lambda: now[0], path=tmp_path / "approvals.json")
    r = a.request("post", "page", {"text": "launch day"})
    a.grant(r.digest, "owner", "post text approved")
    now[0] += 61
    with pytest.raises(ApprovalRequired):
        a.consume("post", "page", {"text": "launch day"})
    pending = a.waiting()[0]
    assert a.decline(pending.digest).target == "page"
    assert a.waiting() == []


def test_in_memory_mode_writes_no_file(tmp_path):
    a = Approvals()
    r = a.request("send_email", "x@example.com", {"body": "hi"})
    a.grant(r.digest, "owner", "fine to send this")
    a.consume("send_email", "x@example.com", {"body": "hi"})
    assert list(tmp_path.iterdir()) == []
