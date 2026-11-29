"""할 일마다 '작업하는 곳' — VSCode 폴더 또는 링크. 🗂 버튼·블록 시작 때 이곳을 연다.

찾는 순서 (먼저 맞는 것):
  1. 사용자가 정해 둔 곳 (meta 'places', 대시보드 '작업 곳 정하기…' · `bin/pa place <키> <폴더|링크>`)
  2. 규칙 config/places.yaml — 과목(꼬리표, 또는 제목 맨 앞)·제목 단어로 폴더/링크 (견본 config/places.example.yaml)
  3. 공부 과목 꼬리표 (config/courses.yaml 에 있는 과목) → study_system
  4. 이름이 같은 기본 할 일의 폴더·링크
  없으면 None → 대시보드가 "어디서 작업해요?" 하고 묻는다 (정하면 1번에 저장).
2~4 는 직접 넣은 할 일(todo)만. 강의·Canvas 과제는 여기서 다루지 않는다 (원래 🗂 VSCode 작업 창: 강의 → study_system, 과제 → report).
"""
import json
import os
import re
from pathlib import Path

from pa import db
from pa.config import load_yaml

META = "places"


def _norm(kind, target):
    """(kind, target) 확인·정리. 이상하면 ValueError."""
    target = str(target or "").strip()
    if kind == "link":
        if not re.match(r"https?://", target):
            raise ValueError("링크는 http:// 또는 https:// 로 시작해야 합니다")
        return target
    if kind == "vscode":
        p = Path(os.path.expanduser(target.rstrip("/\\") or target))
        if not p.is_dir():
            raise ValueError(f"폴더가 없습니다: {target}")
        return str(p)
    raise ValueError("종류는 VSCode 폴더 또는 링크")


def saved(conn):
    return json.loads(db.get_meta(conn, META) or "{}")


def set_place(conn, key, kind=None, target=None):
    """정해 둔다. kind 가 없으면 지운다 (다시 짐작)."""
    allp = saved(conn)
    if not kind:
        allp.pop(key, None)
    else:
        allp[key] = {"kind": kind, "target": _norm(kind, target)}
    db.set_meta(conn, META, json.dumps(allp, ensure_ascii=False))
    conn.commit()
    return allp.get(key)


def _rules():
    try:
        return load_yaml("places").get("rules") or []
    except (OSError, AttributeError):
        return []


def _rule_hit(r, course, title):
    want = r.get("course")
    if want and want not in (course or "") and not title.startswith(want):  # 꼬리표가 없어도 제목이 'HRA …' 면
        return False
    if any(w in title for w in r.get("not") or []):
        return False
    words = r.get("words") or []
    return not words or any(w in title for w in words)


def guess(conn, task):
    """task(dict 또는 Task) → {kind, target, why} 또는 None."""
    g = (lambda k: task.get(k)) if isinstance(task, dict) else (lambda k: getattr(task, k, None))
    key, kind, course, title = g("key"), g("kind"), g("course") or "", g("title") or ""
    s = saved(conn).get(key)
    if s:
        return {**s, "why": "정해 둔 곳"}
    if kind != "todo":  # 강의·과제·퀴즈는 원래 여는 곳이 있다 (정해 두면 위에서 그곳)
        return None
    for r in _rules():
        if not _rule_hit(r, course, title):
            continue
        for k in ("folder", "link"):
            if r.get(k):
                pk = "vscode" if k == "folder" else "link"
                try:
                    return {"kind": pk, "target": _norm(pk, r[k]), "why": "규칙 " + (r.get("name") or "")}
                except ValueError:
                    break  # 없는 폴더 — 다음 규칙
    if course:
        from pa import materials
        if materials.course_dirs(course):
            return {"kind": "vscode", "target": str(materials._cfg()["root"]), "why": "공부 과목"}
    for d in json.loads(db.get_meta(conn, "default_tasks") or "[]"):
        if d.get("title") and d["title"] in title:
            return {"kind": d["kind"], "target": d["target"], "why": "기본 할 일"}
    return None


def open_place(p):
    """정해진 곳을 연다. 실패하면 ValueError."""
    from pa import materials, osutil
    if p["kind"] == "link":
        osutil.open_url(p["target"])
        return "링크"
    if not materials.vscode_folder(p["target"]):
        raise ValueError("VSCode 를 찾지 못했습니다 — VSCode 창이 하나라도 열려 있어야 합니다")
    return "VSCode 폴더"


def short(p):
    if not p:
        return ""
    t = p["target"]
    home = str(Path.home())
    return "~" + t[len(home):] if t.startswith(home) else t
