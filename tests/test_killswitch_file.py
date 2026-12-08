"""File-backed kill switch: a tripped switch survives a restart, and a person resets it from another process."""
import pytest

from guardrails import KillRule, KillSwitch, Tripped


def rules():
    return [KillRule("burst", lambda m: m.get("calls", 0) >= 3, "3 calls since the last reset")]


def test_tripped_switch_survives_a_restart_until_a_person_resets_it(tmp_path):
    path = tmp_path / "killswitch.json"
    server = KillSwitch(rules(), path=path)
    for _ in range(3):
        server.record(calls=1)
    with pytest.raises(Tripped):
        server.guard()

    restarted = KillSwitch(rules(), path=path)          # same file, fresh process
    with pytest.raises(Tripped, match="burst"):
        restarted.guard()

    person = KillSwitch(rules(), path=path)             # the reset happens outside the agent
    with pytest.raises(ValueError):
        person.reset("owner", "ok")
    person.reset("owner", "checked the calls, all intended", clear_metrics=True)
    restarted.guard()                                    # the running instance sees the reset
    assert restarted.status() is None


def test_metrics_carry_across_restarts(tmp_path):
    path = tmp_path / "killswitch.json"
    KillSwitch(rules(), path=path).record(calls=2)
    again = KillSwitch(rules(), path=path)
    again.record(calls=1)                                # 2 before the restart + 1 after
    with pytest.raises(Tripped):
        again.guard()


def test_reset_keeps_metrics_unless_asked(tmp_path):
    ks = KillSwitch(rules(), path=tmp_path / "killswitch.json")
    ks.record(calls=3)
    ks.reset("owner", "rule reviewed, keep counting")
    ks.record(calls=0)                                   # the rule still holds, so it trips again
    assert ks.status() is not None


def test_in_memory_mode_writes_no_file(tmp_path):
    ks = KillSwitch(rules())
    ks.record(calls=3)
    with pytest.raises(Tripped):
        ks.guard()
    assert list(tmp_path.iterdir()) == []
