"""Exact-scope approvals.

An approval covers one action on one target with one payload, identified by a hash. It expires, and it is consumed on
first use. Approving "send this email to Ana" does not approve a different email, a different recipient, or the same
email twice.

By default approvals live in memory. Give `path` and they are kept in a JSON file instead, so a person can approve
from a separate process (a terminal, a review screen) that the agent has no way to call.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path


class ApprovalRequired(PermissionError):
    def __init__(self, request: "Request"):
        super().__init__(f"approval required: {request.action} -> {request.target} [{request.digest}]")
        self.request = request


def digest(action: str, target: str, payload: dict) -> str:
    blob = json.dumps({"a": action, "t": target, "p": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass
class Request:
    action: str
    target: str
    payload: dict
    digest: str


@dataclass
class Approvals:
    ttl_seconds: float = 3600
    granted: dict = field(default_factory=dict)   # digest -> (approver, reason, expires_at)
    pending: dict = field(default_factory=dict)   # digest -> Request
    clock: callable = time.time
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
                    self.granted = {k: tuple(v) for k, v in s.get("granted", {}).items()}
                    self.pending = {k: Request(**v) for k, v in s.get("pending", {}).items()}
                yield
                tmp = p.with_suffix(".tmp")
                tmp.write_text(json.dumps({"granted": self.granted,
                                           "pending": {k: asdict(v) for k, v in self.pending.items()}},
                                          indent=1, ensure_ascii=False))
                os.replace(tmp, p)
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def request(self, action: str, target: str, payload: dict) -> Request:
        r = Request(action, target, payload, digest(action, target, payload))
        with self._state():
            self.pending[r.digest] = r
        return r

    def waiting(self) -> list[Request]:
        """Requests nobody has decided on yet."""
        with self._state():
            return list(self.pending.values())

    def grant(self, d: str, approver: str, reason: str) -> None:
        with self._state():
            if d not in self.pending:
                raise KeyError(f"no pending request {d}")
            if len(reason.strip()) < 8:
                raise ValueError("approvals need a written reason")
            self.granted[d] = (approver, reason.strip(), self.clock() + self.ttl_seconds)
            del self.pending[d]

    def decline(self, d: str) -> Request:
        with self._state():
            return self.pending.pop(d)

    def consume(self, action: str, target: str, payload: dict) -> tuple[str, str]:
        d = digest(action, target, payload)
        with self._state():
            g = self.granted.pop(d, None)
        if g is None or g[2] < self.clock():
            raise ApprovalRequired(self.request(action, target, payload))
        return g[0], g[1]
