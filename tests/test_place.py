"""할 일의 작업하는 곳 (pa/place.py): 정한 곳 → 규칙 → 공부 과목 → 기본 할 일 → 모름(물어봄)."""
import json
from datetime import datetime, timedelta

import pytest

from pa import autoopen, db, place
from pa.model import KST

T0 = datetime(2026, 11, 30, 19, 0, tzinfo=KST)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "PATH", tmp_path / "pa.db")
    (tmp_path / "mvp").mkdir()
    (tmp_path / "hra").mkdir()
    (tmp_path / "study").mkdir()
    rules = {"rules": [
        {"name": "MVP", "course": "HRA", "words": ["MVP"], "folder": str(tmp_path / "mvp")},
        {"name": "없는 폴더", "course": "HRA", "words": ["고전"], "folder": str(tmp_path / "nope")},
        {"name": "나머지", "course": "HRA", "not": ["수업"], "folder": str(tmp_path / "hra")},
        {"name": "링크", "words": ["시트"], "link": "https://example.com/sheet"},
    ]}
    monkeypatch.setattr(place, "load_yaml", lambda n: rules)
    from pa import materials
    monkeypatch.setattr(materials, "_cfg", lambda: {"root": tmp_path / "study", "courses": [{"match": ["생화학"], "materials": "b", "notes": "b"}]})
    c = db.connect()
    return c, tmp_path


def t(title, course="", kind="todo", key=None):
    return {"key": key or "i:" + title, "kind": kind, "course": course, "title": title}


def test_rules_and_fallbacks(env):
    c, tmp = env
    assert place.guess(c, t("HRA MVP 피드백", "HRA"))["target"] == str(tmp / "mvp")
    assert place.guess(c, t("HRA 텍스트 정리"))["target"] == str(tmp / "hra")  # 꼬리표가 없어도 제목이 HRA 로 시작
    assert place.guess(c, t("HRA 고전 텍스트", "HRA"))["target"] == str(tmp / "hra")  # 없는 폴더 규칙은 건너뜀
    assert place.guess(c, t("HRA 수업 12-05", "HRA")) is None  # not 단어
    assert place.guess(c, t("공유 시트 채우기")) == {"kind": "link", "target": "https://example.com/sheet", "why": "규칙 링크"}
    assert place.guess(c, t("생화학 공부", "생화학"))["target"] == str(tmp / "study")
    assert place.guess(c, t("스캔")) is None
    assert place.guess(c, t("10주차 강의", "생화학", kind="lecture")) is None  # 강의·과제는 원래 작업 창


def test_saved_wins_and_default_task(env):
    c, tmp = env
    db.set_meta(c, "default_tasks", json.dumps([{"id": "x", "title": "스캔", "kind": "link", "target": "https://scan"}]))
    assert place.guess(c, t("스캔"))["why"] == "기본 할 일"
    place.set_place(c, "i:스캔", "vscode", str(tmp / "hra") + "/")
    assert place.guess(c, t("스캔")) == {"kind": "vscode", "target": str(tmp / "hra"), "why": "정해 둔 곳"}
    place.set_place(c, "i:스캔")
    assert place.guess(c, t("스캔"))["why"] == "기본 할 일"
    with pytest.raises(ValueError):
        place.set_place(c, "i:스캔", "vscode", str(tmp / "nope"))
    with pytest.raises(ValueError):
        place.set_place(c, "i:스캔", "link", "ftp://x")


def test_todo_block_opens_place_only_when_known(env, monkeypatch):
    c, tmp = env
    monkeypatch.setattr(autoopen, "load_timetable", lambda: {"auto_open": {"late_limit_minutes": 15}})
    db.sync_source(c, "inbox", [
        {"key": "i:HRA MVP 피드백", "kind": "todo", "course": "HRA", "title": "HRA MVP 피드백", "due": None, "earliest": None, "minutes": 60, "url": ""},
        {"key": "i:스캔", "kind": "todo", "course": "", "title": "스캔", "due": None, "earliest": None, "minutes": 60, "url": ""},
    ])
    end = (T0 + timedelta(hours=1)).isoformat()
    c.executemany("INSERT INTO plan VALUES (?, ?, ?, ?, ?)", [("i:HRA MVP 피드백#고정", T0.isoformat(), end, "", None), ("i:스캔", T0.isoformat(), end, "", None)])
    c.commit()
    opened = []
    monkeypatch.setattr(place, "open_place", lambda p: opened.append(p["target"]) or "VSCode 폴더")
    assert autoopen.check(c, T0 + timedelta(minutes=1)) == ["i:HRA MVP 피드백"]
    assert opened == [str(tmp / "mvp")]
