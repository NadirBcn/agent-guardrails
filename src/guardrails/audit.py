"""Append-only, hash-chained audit log: every line includes the hash of the line before, so edits or deletions are
detectable with verify().

write() holds an exclusive lock on the log file while it reads the last hash and appends, so concurrent writers
(threads or processes) cannot both chain onto the same line and fork the chain.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import time
from pathlib import Path


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def write(self, event: str, **fields) -> dict:
        with self.path.open("a+") as fh:
            # The lock is released when the file closes, after the new line is flushed.
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            fh.seek(0)
            lines = fh.read().splitlines()
            prev = json.loads(lines[-1])["hash"] if lines else "genesis"
            rec = {"at": round(time.time(), 3), "event": event, **fields, "prev": prev}
            rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()[:16]
            fh.write(json.dumps(rec, sort_keys=True) + "\n")   # append mode: lands at the end whatever the seek
        return rec

    def records(self) -> list[dict]:
        return [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    def verify(self, head: str | None = None) -> bool:
        """True if every line chains onto the one before. Without `head` this catches local edits but not someone
        who rebuilds the chain or cuts off its end; pass a hash you kept where the agent cannot write, and the chain
        must also still contain it."""
        prev, seen = "genesis", set()
        for rec in self.records():
            body = {k: v for k, v in rec.items() if k != "hash"}
            if rec["prev"] != prev or hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16] != rec["hash"]:
                return False
            prev = rec["hash"]
            seen.add(prev)
        return head is None or head in seen
