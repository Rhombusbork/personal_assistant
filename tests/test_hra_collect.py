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
