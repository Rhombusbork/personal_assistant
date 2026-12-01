"""출력 블록: TODAY.md (VSCode 미리보기용), dashboard/data.js (HTML 대시보드용)."""
import json
import os
import uuid
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from pa import ai, autosubmit, calibrate, db, habits, jobs, materials, names, quiz, schedules, submit
from pa import plan as plan_mod
from pa.config import ROOT, load_timetable
from pa.model import KIND_LABEL, kday, label, now, parse_dt, short_course

TODAY_PATH = ROOT / "TODAY.md"
EVENT_LABEL = {"task_added": "🆕 새 항목", "task_done": "✅ 완료", "task_ignored": "🚫 제외",
               "task_reopened": "↩️ 다시 열림", "task_removed": "🗑 삭제", "due_changed": "🔁 마감 변경",
               "plan_missed": "⏭ 계획 놓침"}



def portal_warnings(conn):
    """포털 시간표: 처음 보는 과목(대면인지 몰라 아직 안 넣음) · 읽기 실패"""
    out = [f"포털 시간표에 처음 보는 과목: {n} — 대면이면 채팅에서 알려 주세요 (지금은 온라인으로 보고 캘린더에 안 넣음)"
           for n in (db.get_meta(conn, "portal_unknown") or "").split("\n") if n]
    if db.get_meta(conn, "portal_error"):
        out.append(f"포털 시간표를 읽지 못함: {db.get_meta(conn, 'portal_error')} — 6시간 뒤 다시 시도 (bin/pa timetable)")
    return out

def dday(due, t_now):
    days = (due.date() - t_now.date()).days
    if days == 0:
        return "🔴 오늘"
    return f"🟠 D-{days}" if days <= 2 else f"D-{days}"


def load_plan(conn):
    return [(r["key"], parse_dt(r["start"]), parse_dt(r["end"]), r["summary"])
            for r in conn.execute("SELECT * FROM plan ORDER BY start")]


def missed(conn, t_now):
    """지난 이틀 동안 시간이 지났는데 안 끝낸 블록의 할 일 [{key, title, start}] (같은 일은 한 번)."""
    out, seen = [], set()
    rows = conn.execute("SELECT e.key, e.detail, t.title FROM events e JOIN tasks t ON t.key = e.key "
                        "WHERE e.type = 'plan_missed' AND e.ts >= ? AND t.status = 'open' ORDER BY e.id DESC",
                        ((t_now - timedelta(days=2)).isoformat(),)).fetchall()
    for r in rows:
        if r["key"] not in seen:
            seen.add(r["key"])
            out.append({"key": r["key"], "title": r["title"], "start": json.loads(r["detail"] or "{}").get("start")})
    return out


def today_md(conn):
    t_now = now()
    cfg = load_timetable()["planner"]
    tasks = {t.key: t for t in db.tasks(conn)}
    open_due = [t for t in tasks.values() if t.status == "open" and t.due and t.due >= t_now]
    plan = load_plan(conn)
    busy = [(parse_dt(r["start"]), parse_dt(r["end"]), r["label"]) for r in conn.execute("SELECT * FROM busy")]
    today = t_now.date()
    today_plan = [p for p in plan if p[1].date() == today]
    today_min = sum(int((e - s).total_seconds() // 60) for _, s, e, _ in today_plan)

    L = [f"# {kday(t_now)} 오늘",
         "",
         f"> 남은 할 일 **{len(open_due)}** · 오늘 계획 **{today_min // 60}시간 {today_min % 60}분** / 한도 "
         f"{cfg['max_minutes_per_day'] // 60}시간 · 갱신 {t_now:%H:%M}"
         f" · Canvas 확인 {fmt_time(db.get_meta(conn, 'canvas_synced_at'))}",
         "> 입력은 [inbox.md](inbox.md) 에서 — 저장하면 자동 반영",
         ""]

    # 주의할 것
    warns = [w for k in ("inbox_warnings", "repo_warnings", "hra_warnings", "hra_pc_warning") for w in (db.get_meta(conn, k) or "").split("\n") if w]
    warns += portal_warnings(conn) + peer_notes(conn) + [f"습관 줄을 읽지 못함: {w}" for w in habits.load()[1]]
    failed = [tasks[k] for k in (db.get_meta(conn, "plan_failed") or "").split(",") if k in tasks]
    if warns or failed:
        L += ["## ⚠️ 확인 필요", ""]
        L += [f"- {w}" for w in warns]
        L += [f"- 마감 전 빈 시간 부족: **{label(t)}** (마감 {kday(t.due)} {t.due:%H:%M}) `{t.key}`" for t in failed]
        L.append("")

    # 오늘 일정 (수업·약속 + 학습 계획)
    rows = [(s, e, f"🏫 {n}", "") for s, e, n in busy if s.date() == today]
    for k, s, e, summ in today_plan:
        t = tasks.get(k.split("#")[0])
        rows.append((s, e, summ, f"{dday(t.due, t_now)} {t.due:%H:%M}" if t else ""))
    L += ["## 📅 오늘 일정", ""]
    if rows:
        L += ["| 시간 | 내용 | 마감 |", "|---|---|---|"]
        for s, e, what, due in sorted(rows):
            mark = " ◀ 지금" if s <= t_now < e else ""
            L.append(f"| {s:%H:%M}–{e:%H:%M} | {what}{mark} | {due} |")
    else:
        L.append("오늘 남은 일정이 없습니다.")
    L.append("")

    # 3일 안 마감
    soon = [t for t in open_due if (t.due.date() - today).days <= 3]
    L += ["## ⏰ 3일 안 마감", ""]
    L += [f"- {dday(t.due, t_now)} {t.due:%H:%M} · [{KIND_LABEL[t.kind]}] {label(t)} `{t.key}`" for t in soon] or ["없음"]
    L.append("")

    # 앞으로의 계획 (오늘 이후)
    L += ["## 🗓 앞으로의 계획", ""]
    day = None
    for k, s, e, summ in plan:
        if s.date() <= today:
            continue
        if s.date() != day:
            day = s.date()
            L.append(f"\n**{kday(s)}**\n")
        L.append(f"- {s:%H:%M}–{e:%H:%M} {summ}")
    L.append("")

    # 기한 없는 할 일
    someday = [t for t in tasks.values() if t.status == "open" and not t.due and not (t.slot_end and t.slot_end > t_now)]
    if someday:
        L += ["## 📌 기한 없는 할 일", ""] + [f"- {label(t)}" for t in someday] + [""]

    # 최근 변화 (24시간)
    since = (t_now - timedelta(hours=24)).isoformat()
    evs = conn.execute("SELECT * FROM events WHERE ts >= ? AND type IN ({}) ORDER BY id DESC LIMIT 15".format(
        ",".join("?" * len(EVENT_LABEL))), (since, *EVENT_LABEL)).fetchall()
    if evs:
        L += ["## 🧾 최근 24시간 기록", ""]
        for ev in evs:
            t = tasks.get(ev["key"])
            name = label(t) if t else ev["key"]
            extra = ""
            if ev["type"] == "due_changed" and ev["detail"]:
                d = json.loads(ev["detail"])
                extra = f" ({fmt_time(d.get('old'))} → {fmt_time(d.get('new'))})"
            L.append(f"- {parse_dt(ev['ts']):%H:%M} {EVENT_LABEL[ev['type']]} {name}{extra}")
        L.append("")

    L += ["---", "", "<sub>자동 생성 파일 — 직접 고치지 마세요. 완료·제외는 inbox.md 의 `## 완료`, `## 제외` 에 키를 적으면 됩니다.</sub>", ""]
    return "\n".join(L)


def fmt_time(iso):
    dt = parse_dt(iso) if iso else None
    return f"{kday(dt)} {dt:%H:%M}" if dt else "-"


def peer_notes(conn):
    """두 PC 같이 쓰기: 대기 PC 라는 안내 + 맞추기 문제 (pa/peer.py)."""
    from pa import peer
    p = peer.get()
    if not p.enabled():
        return []
    notes = [w for w in (db.get_meta(conn, "peer_warnings") or "").split("\n") if w]
    if not p.is_leader():
        st = p.status()
        who = st["leader_host"] or "?"
        ago = f" · 신호 {int((time.time() - float(st['leader_at'])) // 60)}분 전" if st["leader_at"] else ""
        notes.insert(0, f"🖥 대기 PC — 계획·캘린더·Canvas 는 일하는 PC({who}{ago})가 합니다. 이 PC 에서 한 입력은 1~2분 뒤 반영"
                        + (f" (보낼 입력 {st['pending']}건)" if st["pending"] else ""))
    return notes


def write(conn):
    TODAY_PATH.write_text(today_md(conn), encoding="utf-8")
    write_dashboard(conn)


DASH_DATA = ROOT / "dashboard" / "data.js"


def dashboard_data(conn):
    t_now = now()
    cfg = load_timetable()["planner"]
    all_tasks = db.tasks(conn)
    by_key = {t.key: t for t in all_tasks}

    from pa import place

    def task_json(t):
        pl = place.guess(conn, t)  # 작업하는 곳 (🗂 · 블록 시작 때 열기) — 모르면 None → 화면이 물어봄
        return {"key": t.key, "kind": t.kind, "course": short_course(t.course), "title": t.title,
                "due": t.due.isoformat() if t.due else None, "status": t.status, "minutes": t.minutes,
                "source": t.source, "url": t.url,
                "place": {**pl, "short": place.short(pl)} if pl else None,
                "slot": [t.earliest.isoformat(), t.slot_end.isoformat()] if t.slot_end else None}

    upcoming = [task_json(t) for t in all_tasks
                if t.status == "open" and t.due and t_now - timedelta(days=1) <= t.due <= t_now + timedelta(days=21)]
    why = json.loads(db.get_meta(conn, "plan_why") or "{}")
    plan = [{"key": k, "task": k.split("#")[0], "start": s.isoformat(), "end": e.isoformat(), "summary": summ,
             "why": why.get(k, ""), "kind": by_key[k.split("#")[0]].kind if k.split("#")[0] in by_key else "todo",
             "fixed": "#고정" in k, "habit": k.startswith("h:")}  # 직접 정한 시간 (계획기가 옮기지 않음) · 습관
            for k, s, e, summ in load_plan(conn)]
    busy = [{"start": r["start"], "end": r["end"], "label": r["label"]} for r in conn.execute("SELECT * FROM busy")]

    # 과목별 진행: 추적한 항목 중 완료 비율 (제외·삭제 빼고)
    progress = {}
    for t in all_tasks:
        if t.status in ("ignored", "gone") or not t.course:
            continue
        p = progress.setdefault(short_course(t.course), {"done": 0, "total": 0})
        p["total"] += 1
        p["done"] += t.status == "done"

    since = (t_now - timedelta(days=13)).date()
    done_by_day = {}
    for r in conn.execute("SELECT ts FROM events WHERE type = 'task_done' AND ts >= ?", (since.isoformat(),)):
        d = r["ts"][:10]
        done_by_day[d] = done_by_day.get(d, 0) + 1

    warns = [w for k in ("inbox_warnings", "repo_warnings", "hra_warnings", "hra_pc_warning") for w in (db.get_meta(conn, k) or "").split("\n") if w]
    warns += portal_warnings(conn) + peer_notes(conn)
    if db.get_meta(conn, "last_error"):
        warns.append(f"마지막 동기화 문제: {db.get_meta(conn, 'last_error')} (자세한 내용: data/pa.log)")
    ack = db.get_meta(conn, "ack_phone") or "0"
    fails = conn.execute("SELECT ts, detail FROM events WHERE type = 'phone_input_failed' AND ts > ? ORDER BY ts",
                         (ack,)).fetchall()
    if fails:
        def what(r):
            d = json.loads(r["detail"] or "{}")
            name = f"'{d['title']}' " if d.get("title") else ""
            why = f": {d['error']}" if d.get("error") else ""
            return f"{fmt_time(r['ts'])} {name}{why}".strip()
        warns.append(f"휴대폰 입력 {len(fails)}건을 반영하지 못했습니다 ({' / '.join(what(r) for r in fails[:3])}) "
                     "— 휴대폰에서 다시 입력해 주세요 [ack:phone]")
    ack = db.get_meta(conn, "ack_auto") or "0"  # 자동 조작 알림: 출석 안 잡힘 · 안 냄 · 확인창에서 멈춤 · 시험 30분 전 점검
    for r in conn.execute("SELECT e.type, e.key, e.ts, e.detail, t.status FROM events e LEFT JOIN tasks t ON t.key = e.key "
                          "WHERE e.type IN ('attendance_missing', 'submit_missing', 'lecture_alert', 'exam_check') AND e.ts > ? AND e.ts >= ? ORDER BY e.id",
                          (ack, (t_now - timedelta(hours=12)).isoformat())):
        d = json.loads(r["detail"] or "{}")
        if r["key"] and r["status"] != "open":
            continue
        if r["type"] == "attendance_missing":
            warns.append(f"출석이 아직 안 잡혔어요: {d.get('title')} (마감 {fmt_time(d.get('due'))}) — 남은 부분을 들어 주세요 [ack:auto]")
        elif r["type"] == "submit_missing":
            warns.append(f"아직 안 냈어요: {d.get('title')} (마감 {fmt_time(d.get('due'))}) [ack:auto]")
        elif r["type"] == "lecture_alert":
            warns.append(f"{d.get('msg')} [ack:auto]")
        elif d.get("issues"):
            warns.append(f"시험·퀴즈 {fmt_time(d.get('start'))} 전 점검: {d.get('title')} — {' / '.join(d['issues'])} [ack:auto]")
    ack = db.get_meta(conn, "ack_hidden") or "0"
    for r in conn.execute("SELECT e.key, e.detail, t.title, t.due FROM events e JOIN tasks t ON t.key = e.key "
                          "WHERE e.type = 'rule_hidden' AND e.ts > ? AND t.status = 'ignored' ORDER BY e.ts", (ack,)):
        rule = json.loads(r["detail"] or "{}").get("rule", "")
        warns.append(f"제외 규칙 '{rule}' 이(가) 새 과제를 숨겼어요: {r['title']} (마감 {fmt_time(r['due'])}) "
                     f"[keep={r['key']}] [ack:hidden]")
    tt = load_timetable()
    end = datetime.fromisoformat(tt["semester_end"]).date()
    left = (end - t_now.date()).days
    if left < 0:
        warns.append("학기가 끝났습니다 — 다음 학기 시간표·학기 날짜를 채팅에서 알려 주세요 (config/timetable.yaml)")
    elif left <= 7:
        warns.append(f"종강({end:%m/%d})까지 {left}일 — 다음 학기 시간표가 나오면 채팅에서 알려 주세요")
    lx = db.get_meta(conn, "learningx_error") or db.get_meta(conn, "learningx_lecture_error")
    if lx and "로그인" in lx:  # 로그인 만료 → 다시 로그인 버튼
        warns.append(f"강의 플랫폼(LearningX) 로그인 필요: {lx}")
    elif lx:  # 시간 초과 같은 일시적 오류
        warns.append(f"강의 플랫폼 확인 중 일시적 오류 ({lx}) — 다음 확인 때 다시 시도합니다")
    warns += [f"마감 전 빈 시간 부족: {label(by_key[k])}" for k in (db.get_meta(conn, "plan_failed") or "").split(",")
              if k in by_key]
    return {
        "generated": t_now.isoformat(), "canvasSynced": db.get_meta(conn, "canvas_synced_at"),
        "cap": cfg["max_minutes_per_day"], "dayStart": cfg["day_start"], "dayEnd": cfg["day_end"],
        "tasks": upcoming, "plan": plan, "busy": busy, "warnings": warns,
        "progress": [{"course": c, **v} for c, v in sorted(progress.items())],
        "doneByDay": done_by_day,
        "someday": [task_json(t) for t in all_tasks if t.status == "open" and not t.due and not (t.slot_end and t.slot_end > t_now)],
        "slotted": [task_json(t) for t in all_tasks if t.status == "open" and not t.due and t.slot_end and t.slot_end > t_now],
        "plannedAt": db.get_meta(conn, "planned_at"),
        "courses": sorted({short_course(t.course) for t in all_tasks if t.course}),
        "active": active_json(conn, by_key),
        "downloads": materials.pending_downloads(conn),
        "jobs": jobs.recent(conn),
        "ai": ai.name(),
        "links": _link_names(conn, {t.key for t in all_tasks if t.status == "open"}),
        "exams": _exam_suggestions(conn),
        "grades": new_grades(conn),
        "redo": _redo(conn),
        "defaults": defaults(conn),
        "weekReview": week_review(conn, t_now),
        "excluded": inbox_excluded(conn),
        "quiz": quiz.status(conn),
        "semester": semester_weeks(all_tasks, t_now),
        "notices": [dict(r) for r in conn.execute(
            "SELECT id, course, title, posted_at, summary, url FROM notices WHERE status = 'new' ORDER BY posted_at DESC")],
        "suggestions": json.loads(db.get_meta(conn, "notice_suggestions") or "[]"),
        "slack": json.loads(db.get_meta(conn, "slack") or "null"),
        "calibration": calibrate.describe(conn),
        "eveningReview": cfg.get("evening_review", "21:00"),
        "recent": recent_changes(conn, by_key, t_now),
        "courseFolders": [c["match"][0] for c in materials._cfg()["courses"]],
        "todayDone": [task_json(by_key[r["key"]]) for r in conn.execute(
            "SELECT key FROM tasks WHERE status = 'done' AND done_at >= ? ORDER BY done_at",
            (t_now.replace(hour=0, minute=0).isoformat(),)) if r["key"] in by_key],
        "recentDone": [dict(task_json(by_key[r["key"]]), doneAt=r["done_at"]) for r in conn.execute(  # 끝낸 것 (되살리기용, 3일)
            "SELECT key, done_at FROM tasks WHERE status = 'done' AND done_at >= ? ORDER BY done_at DESC LIMIT 40",
            ((t_now - timedelta(days=3)).isoformat(),)) if r["key"] in by_key],
        "sessionsToday": [dict(r) for r in conn.execute(
            "SELECT key, start, end, minutes FROM sessions WHERE start >= ? ORDER BY start",
            (t_now.replace(hour=0, minute=0).isoformat(),))],
        "worklog": worklog(conn, by_key, t_now),
        "submissions": [dict(x, course=short_course(x["course"])) for x in submit.recent(conn)],  # 제출 기록 (휴대폰에서도 확인)
        "reviews": autosubmit.reviews(conn),          # 자동으로 냈고 ✅ 완성을 기다리는 것
        "notes": db.notes(conn),                       # 작은 창의 짧은 이름·메모
        "short": {t.key: names.short_name(t.title, short_course(t.course)) for t in all_tasks if t.status == "open"},
        "courseColors": json.loads(db.get_meta(conn, "course_colors") or "{}"),
        "played": plan_mod._played(conn),              # 강의: 비서가 틀어 준 분 (남은 분 짐작)
        "missed": missed(conn, t_now),                 # 놓친 블록 (다시 짜기 버튼)
        "pc": {"awakeUntil": db.get_meta(conn, "pc_awake_until") or None, "sleepAsked": db.get_meta(conn, "pc_sleep_at") or None,
               "sleptAt": db.get_meta(conn, "pc_slept_at") or None,
               "checkEvery": int((load_timetable().get("power") or {}).get("phone_check_minutes", 30) or 0)},
        "autoSubmits": autosubmit.upcoming(conn, t_now),  # 자동 제출 예정·결과
        "schedules": schedules.listing(conn, t_now),       # 고급 예약 목록
        "scheduleBlocks": schedules.blocks(conn, t_now - timedelta(days=t_now.weekday() + 7), t_now + timedelta(days=28)),
        "scheduleMeta": {"actions": schedules.ACTIONS, "every": schedules.EVERY, "folders": list(schedules.folders()),
                         "needsTask": sorted(schedules.NEEDS_TASK)},
    }


def worklog(conn, by_key, t_now, days=14):
    """한 일 기록 창: 최근 days 일의 직접 적은 기록 + ⏱ 로 잰 기록 (새것부터)."""
    from datetime import timedelta
    since = (t_now - timedelta(days=days - 1)).date().isoformat()
    rows = [{"id": r["id"], "day": r["day"], "title": r["title"], "minutes": r["minutes"], "at": r["created"], "src": "manual"}
            for r in conn.execute("SELECT * FROM worklog WHERE day >= ?", (since,))]
    for r in conn.execute("SELECT key, start, minutes FROM sessions WHERE start >= ? AND minutes IS NOT NULL", (since,)):
        t = by_key.get(r["key"])
        rows.append({"day": r["start"][:10], "title": t.title if t else r["key"], "minutes": r["minutes"], "at": r["start"], "src": "timer"})
    return sorted(rows, key=lambda x: (x["day"], x["at"]), reverse=True)


CHANGE_LABEL = {"task_added": "🆕 새로 생김", "due_changed": "🔁 마감 바뀜", "material_downloaded": "📥 자료 받음",
                "job_done": "🤖 작업 완료", "grade_posted": "🎓 점수 나옴"}


def recent_changes(conn, by_key, t_now):
    """지난 24시간 동안 바뀐 것 (아침 브리핑용). 자동 완료(제출·수강 감지)도 포함."""
    rows = conn.execute("SELECT ts, type, key, detail FROM events WHERE ts >= ? ORDER BY id DESC LIMIT 60",
                        ((t_now - timedelta(hours=24)).isoformat(),)).fetchall()
    out = []
    for r in rows:
        d = json.loads(r["detail"]) if r["detail"] else {}
        t = by_key.get(r["key"])
        name = label(t) if t else d.get("file") or r["key"] or ""
        if r["type"] == "task_done" and d.get("by") == "auto":
            out.append({"ts": r["ts"], "label": "✅ 자동 완료 (제출·수강 확인)", "name": name})
        elif r["type"] in CHANGE_LABEL and not (r["type"] == "task_added" and t and t.source == "inbox"):
            out.append({"ts": r["ts"], "label": CHANGE_LABEL[r["type"]], "name": name})
    return out[:20]


EXAM = re.compile(r"(?<!임상)시험|고사")  # '임상시험' 같은 말은 시험이 아님


def semester_weeks(all_tasks, t_now):
    """종강까지 주별 마감 (지난 주 포함 — 이번 학기 전체 모습)."""
    tt = load_timetable()
    start = datetime.fromisoformat(tt["semester_start"]).date()
    end = datetime.fromisoformat(tt["semester_end"]).date()
    start -= timedelta(days=start.weekday())  # 월요일부터
    weeks = []
    d = start
    while d <= end:
        nxt = d + timedelta(days=7)
        its = [{"key": t.key, "title": t.title, "course": short_course(t.course), "kind": t.kind, "status": t.status,
                "due": t.due.isoformat(), "url": t.url, "source": t.source, "minutes": t.minutes,
                "exam": bool(EXAM.search(t.title)) and "@복습" not in t.key}
               for t in all_tasks if t.due and d <= t.due.date() < nxt and t.status in ("open", "done")
               and "@복습" not in t.key]
        weeks.append({"start": d.isoformat(), "items": sorted(its, key=lambda x: x["due"]),
                      "minutes": sum(t.minutes for t in all_tasks if t.due and d <= t.due.date() < nxt and t.status == "open")})
        d = nxt
    return weeks


def defaults(conn):
    """기본 할 일 [{id, title, kind: 'vscode'|'link', target}] — 급한 일이 없을 때 맨 위에 (대시보드에서 관리)."""
    return json.loads(db.get_meta(conn, "default_tasks") or "[]")


def set_defaults(conn, items):
    """목록 전체를 저장 (순서 = 보이는 순서). 형식이 이상하면 ValueError."""
    out = []
    for it in items:
        title, kind, target = str(it.get("title", "")).strip(), it.get("kind"), str(it.get("target", "")).strip()
        if not title or kind not in ("vscode", "link") or not target:
            raise ValueError("이름·종류·경로(링크)를 모두 넣어 주세요")
        if kind == "link" and not re.match(r"https?://", target):
            raise ValueError("링크는 http:// 또는 https:// 로 시작해야 합니다")
        if kind == "vscode":
            target = str(Path(os.path.expanduser(target)))
            if not Path(target).is_dir():
                raise ValueError(f"폴더가 없습니다: {target}")
        out.append({"id": it.get("id") or uuid.uuid4().hex[:8], "title": title, "kind": kind, "target": target})
    db.set_meta(conn, "default_tasks", json.dumps(out, ensure_ascii=False))
    conn.commit()
    return out


def _redo(conn):
    from pa import plan
    return plan.redo_days(conn)


def new_grades(conn):
    """[확인] 이후 새로 나온 점수 (Canvas 확인 때 모은 것 — 요청 추가 없음)."""
    ack = parse_dt(db.get_meta(conn, "ack_grades"))
    out = [dict(g, course=short_course(g["course"])) for g in json.loads(db.get_meta(conn, "grades") or "[]")
           if ack and parse_dt(g["graded_at"]) > ack]
    return sorted(out, key=lambda g: g["graded_at"], reverse=True)


def week_review(conn, t_now):
    """이번 주 돌아보기 (코드로 숫자만): 끝낸 일, ⏱ 기록, 놓친 것, 다음 주 몰림."""
    monday = (t_now - timedelta(days=t_now.weekday())).replace(hour=0, minute=0)
    nxt, after = monday + timedelta(days=7), monday + timedelta(days=14)
    done = {}
    for r in conn.execute("SELECT kind FROM tasks WHERE status = 'done' AND done_at >= ?", (monday.isoformat(),)):
        done[r["kind"]] = done.get(r["kind"], 0) + 1
    tracked = conn.execute("SELECT COALESCE(SUM(minutes), 0), COUNT(*) FROM sessions WHERE start >= ? AND minutes IS NOT NULL",
                           (monday.isoformat(),)).fetchone()
    estimated = conn.execute("SELECT COALESCE(SUM(COALESCE(t.minutes_override, t.minutes)), 0) FROM sessions s "
                             "JOIN tasks t ON t.key = s.key WHERE s.start >= ? AND s.minutes IS NOT NULL",
                             (monday.isoformat(),)).fetchone()[0]
    missed = [{"title": r["title"], "kind": r["kind"], "due": r["due"]} for r in conn.execute(
        "SELECT title, kind, due FROM tasks WHERE status = 'open' AND kind IN ('lecture', 'assignment', 'quiz') "
        "AND due >= ? AND due < ? ORDER BY due", (monday.isoformat(), t_now.isoformat()))]
    upcoming = [r for r in conn.execute("SELECT key, title, COALESCE(minutes_override, minutes) AS m FROM tasks "
                                        "WHERE status = 'open' AND due >= ? AND due < ?", (nxt.isoformat(), after.isoformat()))
                if "@복습" not in r["key"]]
    return {"from": monday.isoformat(), "done": done, "doneTotal": sum(done.values()),
            "trackedMinutes": tracked[0], "trackedCount": tracked[1], "trackedEstimate": estimated,
            "missed": missed, "nextCount": len(upcoming), "nextMinutes": sum(r["m"] or 0 for r in upcoming),
            "nextExams": [r["title"] for r in upcoming if EXAM.search(r["title"])]}


def _link_names(conn, keys):
    from pa import links
    try:
        return links.summary_map(conn, keys)
    except Exception:
        return {}


def _exam_suggestions(conn):
    from pa import exams
    try:
        return exams.suggestions(conn)
    except Exception:
        return []


def inbox_excluded(conn):
    from pa import inbox
    try:
        return inbox.excluded(conn)
    except OSError:
        return []


def active_json(conn, by_key):
    row = db.active_session(conn)
    if not row:
        return None
    t = by_key.get(row["key"])
    return {"key": row["key"], "start": row["start"], "title": label(t) if t else row["key"],
            "kind": t.kind if t else "todo", "estimate": t.minutes if t else None}


def write_dashboard(conn):
    DASH_DATA.parent.mkdir(exist_ok=True)
    data = json.dumps(dashboard_data(conn), ensure_ascii=False, indent=1)
    DASH_DATA.write_text(f"// 자동 생성 — 직접 고치지 마세요\nwindow.PA_DATA = {data};\n", encoding="utf-8")
