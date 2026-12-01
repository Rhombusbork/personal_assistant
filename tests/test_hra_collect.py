from datetime import datetime

from pa import hra_collect


def test_due_slot_after_slot():
    assert hra_collect.due_slot(datetime(2026, 12, 1, 12, 50), None) == "2026-12-01 12:40"


def test_due_slot_done_already():
    assert hra_collect.due_slot(datetime(2026, 12, 1, 12, 50), "2026-12-01 12:40") is None


def test_due_slot_before_first_slot_uses_yesterday_late():
    assert hra_collect.due_slot(datetime(2026, 12, 2, 0, 30), None) == "2026-12-01 22:40"


def test_due_slot_too_late():
    assert hra_collect.due_slot(datetime(2026, 12, 1, 16, 0), None) is None
    assert hra_collect.due_slot(datetime(2026, 12, 2, 7, 0), None) is None


class _P:
    def __init__(self, rc):
        self.returncode = rc

    def poll(self):
        return self.returncode


def test_retry_once_after_failure(monkeypatch, tmp_path):
    from pa import db
    monkeypatch.setattr(db, "PATH", tmp_path / "t.db")   # 진짜 비서 DB 는 건드리지 않는다
    conn = db.connect()
    started = []
    monkeypatch.setattr(hra_collect.subprocess, "Popen", lambda *a, **k: started.append(a) or _P(None))
    monkeypatch.setattr(hra_collect, "LOG", tmp_path / "log")
    monkeypatch.setattr(hra_collect, "_proc", {"p": None, "slot": None})
    for k in ("hra_pc_slot", "hra_pc_retry_at", "hra_pc_retried"):
        db.set_meta(conn, k, "")
    t = datetime(2026, 12, 1, 12, 45)
    assert hra_collect.check(conn, now=t) == "2026-12-01 12:40"
    hra_collect._proc["p"] = _P(1)                       # 실패로 끝남
    assert hra_collect.check(conn, now=t) is None        # 바로는 다시 안 함
    later = datetime.now() + hra_collect.timedelta(minutes=41)
    assert hra_collect.check(conn, now=later) == "2026-12-01 12:40"
    hra_collect._proc["p"] = _P(1)                       # 또 실패
    assert hra_collect.check(conn, now=later + hra_collect.timedelta(minutes=50)) is None
    assert len(started) == 2
