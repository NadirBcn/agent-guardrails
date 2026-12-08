"""Kill rules written before launch. Each rule looks at running metrics; the first that fires trips the switch and
every guarded tool refuses to act until a human resets it.

By default the switch lives in memory. Give `path` and its state (why it tripped, and the running metrics) is kept in
a JSON file instead, so restarting the agent or server does not quietly clear a tripped switch, and a person can reset
it from a separate process the agent has no way to call.
"""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


class Tripped(RuntimeError):
    pass


@dataclass
class KillRule:
    name: str
    check: Callable[[dict], bool]
    explanation: str


@dataclass
class KillSwitch:
    rules: list[KillRule]
    tripped_by: str | None = None
    metrics: dict = field(default_factory=dict)
    path: str | Path | None = None                # optional shared file, see the module docstring

    @contextmanager
    def _state(self):
        """With a file: lock it, load it, let the caller change the state, save it. Without one: do nothing."""
        if self.path is None:
            yield
            return
        p = Path(self.path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p.with_suffix(".lock"), "a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                if p.exists():
                    s = json.loads(p.read_text())
                    self.tripped_by, self.metrics = s.get("tripped_by"), s.get("metrics", {})
                yield
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps({"tripped_by": self.tripped_by, "metrics": self.metrics},
                                          indent=1, ensure_ascii=False))
                os.replace(tmp, p)
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def record(self, **values) -> None:
        with self._state():
            for k, v in values.items():
                self.metrics[k] = self.metrics.get(k, 0) + v
            for rule in self.rules:
                if self.tripped_by is None and rule.check(self.metrics):
                    self.tripped_by = f"{rule.name}: {rule.explanation}"

    def status(self) -> str | None:
        """Why the switch is tripped, or None if it is not."""
        with self._state():
            return self.tripped_by

    def guard(self) -> None:
        reason = self.status()
        if reason:
            raise Tripped(reason)

    def reset(self, who: str, reason: str, *, clear_metrics: bool = False) -> str:
        """Re-arm the switch. Metrics are kept by default, so a rule that still holds trips again on the next
        record(); pass clear_metrics=True when the rule counts from the last reset (e.g. sends per batch)."""
        if len(reason.strip()) < 8:
            raise ValueError("reset needs a written reason")
        with self._state():
            was, self.tripped_by = self.tripped_by, None
            if clear_metrics:
                self.metrics = {}
        return f"reset by {who}: {reason} (was: {was})"
