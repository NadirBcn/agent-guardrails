"""Several processes writing one audit log at once must still produce a single, unbroken hash chain."""
import multiprocessing as mp

from guardrails import AuditLog


def _writer(path, writer_id, n):
    log = AuditLog(path)
    for i in range(n):
        log.write("tick", writer=writer_id, i=i)


def test_concurrent_writers_keep_one_unbroken_chain(tmp_path):
    path = tmp_path / "audit.jsonl"
    ctx = mp.get_context("fork")   # fcntl locks are POSIX-only anyway
    procs = [ctx.Process(target=_writer, args=(path, w, 100)) for w in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    assert [p.exitcode for p in procs] == [0, 0, 0, 0]

    log = AuditLog(path)
    records = log.records()
    assert len(records) == 400
    assert len({r["prev"] for r in records}) == 400   # no two lines chained onto the same parent
    assert log.verify()
