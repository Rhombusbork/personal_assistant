"""SQLite 저장소 (data/pa.db).

tasks   할 일 하나당 한 줄. 출처(canvas/inbox)에서 다시 읽을 때마다 갱신된다.
events  자동 기록 (추가·완료·제외·마감 변경·계획 누락 …) — 시각화와 3단계 재료
plan    현재 학습 계획 (Google Calendar 일정 id 포함)
busy    계획 기간의 대면 수업·약속 (시각화용)
sessions 실제로 한 시간 기록 (⏱) — 예상 시간 보정에 쓴다
jobs    에이전트 작업 대기열과 결과 (🤖 작업 칸)
notices Canvas 과목 공지
schedules 고급 예약 (AI 지시 · 만들어 둔 기능 · PC 깨어 있기 — pa/schedules.py)
slots   직접 정한 할 시간 (시간 정하기 · 시간표에서 끌어 옮기기) — 계획기가 옮기지 않고, 수업·다른 일과 겹쳐도 됨
"""
import json
import sqlite3
from datetime import date, datetime

from pa.config import ROOT
from pa.model import KST, Task, now, parse_dt

PATH = ROOT / "data" / "pa.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  key TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  kind TEXT NOT NULL,
  course TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  due TEXT,
  earliest TEXT,
  slot_end TEXT,                         -- 직접 정한 '할 시간'의 끝 (earliest ~ slot_end 고정 블록)
  minutes INTEGER NOT NULL,
  minutes_override INTEGER,
  url TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',   -- open | done | ignored | gone
  status_by TEXT NOT NULL DEFAULT 'auto', -- auto | cli | inbox
  first_seen TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  done_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  key TEXT,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS plan (
  key TEXT PRIMARY KEY,
  start TEXT NOT NULL,
  end TEXT NOT NULL,
  summary TEXT NOT NULL,
  event_id TEXT
);
CREATE TABLE IF NOT EXISTS busy (start TEXT NOT NULL, end TEXT NOT NULL, label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS jobs (               -- 에이전트 작업 (보고서 초안 등)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,                           -- report | …
  key TEXT,
  title TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',        -- queued | running | done | failed
  step TEXT NOT NULL DEFAULT '',
  result TEXT,                                  -- 결과 파일 경로
  error TEXT,
  claude INTEGER NOT NULL DEFAULT 0,            -- Claude(구독) 호출 횟수
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notices (            -- Canvas 과목 공지
  id TEXT PRIMARY KEY,
  course TEXT NOT NULL,
  title TEXT NOT NULL,
  text TEXT NOT NULL,
  posted_at TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'new',           -- new | read
  summary TEXT                                  -- 🤖 한 줄 요약 (버튼을 눌렀을 때만)
);
CREATE TABLE IF NOT EXISTS sessions (           -- 실제로 한 시간 (⏱ 시작 ~ 끝)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL,
  start TEXT NOT NULL,
  end TEXT,                                     -- NULL = 진행 중
  minutes INTEGER
);
CREATE TABLE IF NOT EXISTS slots (              -- 직접 정한 할 시간. 계획 키는 '<할 일 키>#고정<id>'
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL,                            -- 할 일 키
  start TEXT NOT NULL,
  end TEXT NOT NULL,
  part INTEGER NOT NULL DEFAULT 0,              -- 0 = 그 일 전체를 이 시간에 (자동 배치 안 함) / n = 나눈 조각 하나만 옮김 (나머지는 자동) / -1 = 복제한 시간
  created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedules (          -- 고급 예약: 정한 시각에 AI 지시·만들어 둔 기능 (pa/schedules.py)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  start TEXT NOT NULL,                          -- 첫 회 시작 (반복이면 이 요일·시각으로)
  end TEXT NOT NULL,
  every TEXT NOT NULL DEFAULT '',               -- '' | daily | weekly
  action TEXT NOT NULL,
  args TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run TEXT,                                -- 마지막으로 실행(또는 건너뛴) 회차의 시작
  created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task_notes (         -- 시간표 작은 창: 블록에 보일 짧은 이름 · 메모 (계획 키의 앞부분 = 할 일 키, 습관은 'h:이름')
  key TEXT PRIMARY KEY,
  short TEXT,
  memo TEXT,
  updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS worklog (            -- 한 일 기록 (직접 적은 것: 무엇을 · 몇 분)
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,                            -- YYYY-MM-DD
  title TEXT NOT NULL,
  minutes INTEGER NOT NULL,
  created TEXT NOT NULL
);
"""

FIELDS = ("kind", "course", "title", "due", "earliest", "slot_end", "minutes", "url")


_READY = set()  # 이 프로세스에서 표를 이미 만든 DB 경로 (화면이 30초마다 읽을 때 매번 다시 만들지 않게)


def connect():
    PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL: 엔진이 쓰는 동안에도 화면이 기다리지 않고 읽는다. NORMAL: 커밋마다 디스크 동기화는 안 함 (WAL 에선 안전)
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA journal_size_limit = 1048576")  # 체크포인트 뒤 WAL 파일을 1 MB 로 줄인다 (안 그러면 4 MB 로 남음)
    if str(PATH) not in _READY:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        if "slot_end" not in {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}:  # 예전 DB
            conn.execute("ALTER TABLE tasks ADD COLUMN slot_end TEXT")
        _READY.add(str(PATH))
    return conn


def log(conn, type_, key=None, **detail):
    conn.execute("INSERT INTO events (ts, type, key, detail) VALUES (?, ?, ?, ?)",
                 (now().isoformat(), type_, key, json.dumps(detail, ensure_ascii=False) if detail else None))


def get_meta(conn, k, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return row["v"] if row else default


def set_meta(conn, k, v):
    conn.execute("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (k, v))


def sync_source(conn, source, items, mark_missing_gone=False):
    """출처에서 읽은 항목들을 반영하고 변화를 events 에 기록한다.

    items: dict(key, kind, course, title, due, earliest, minutes, url, [done])
    done=True 는 출처가 '이미 끝남'을 알려준 경우 (Canvas 제출 완료 등).
    """
    ts = now().isoformat()
    seen = set()
    for it in items:
        seen.add(it["key"])
        row = conn.execute("SELECT * FROM tasks WHERE key = ?", (it["key"],)).fetchone()
        vals = [it.get(f) for f in FIELDS]
        if row is None:
            status = "done" if it.get("done") else "open"
            conn.execute(
                f"INSERT INTO tasks (key, source, {', '.join(FIELDS)}, status, first_seen, updated_at, done_at)"
                f" VALUES (?, ?, {', '.join('?' * len(FIELDS))}, ?, ?, ?, ?)",
                (it["key"], source, *vals, status, ts, ts, ts if status == "done" else None))
            if status == "open":
                log(conn, "task_added", it["key"], title=it["title"], source=source)
            continue
        if row["due"] != it.get("due") and row["status"] == "open":
            log(conn, "due_changed", it["key"], old=row["due"], new=it.get("due"))
        conn.execute(f"UPDATE tasks SET {', '.join(f + ' = ?' for f in FIELDS)}, updated_at = ? WHERE key = ?",
                     (*vals, ts, it["key"]))
        if row["status"] == "gone":
            set_status(conn, it["key"], "open", "auto")
        if it.get("done") and row["status"] == "open":
            set_status(conn, it["key"], "done", "auto")
    if mark_missing_gone:
        for row in conn.execute("SELECT key, status FROM tasks WHERE source = ? AND status IN ('open', 'ignored')",
                                (source,)).fetchall():
            if row["key"] not in seen:
                set_status(conn, row["key"], "gone", "auto")


def set_status(conn, key, status, by):
    row = conn.execute("SELECT status FROM tasks WHERE key = ?", (key,)).fetchone()
    if row is None or row["status"] == status:
        return False
    conn.execute("UPDATE tasks SET status = ?, status_by = ?, done_at = ?, updated_at = ? WHERE key = ?",
                 (status, by, now().isoformat() if status == "done" else None, now().isoformat(), key))
    log(conn, {"open": "task_reopened", "done": "task_done", "ignored": "task_ignored",
               "gone": "task_removed"}[status], key, by=by)
    return True


def to_task(row):
    return Task(
        key=row["key"], kind=row["kind"], course=row["course"], title=row["title"],
        due=parse_dt(row["due"]), minutes=row["minutes_override"] or row["minutes"], url=row["url"],
        earliest=parse_dt(row["earliest"]), source=row["source"], status=row["status"],
        slot_end=parse_dt(row["slot_end"]) if "slot_end" in row.keys() else None)


def tasks(conn, where="1", params=()):
    rows = conn.execute(f"SELECT * FROM tasks WHERE {where} ORDER BY due IS NULL, due", params).fetchall()
    return [to_task(r) for r in rows]


# ---- 시간 기록 (⏱) ---------------------------------------------------------

def active_session(conn):
    return conn.execute("SELECT * FROM sessions WHERE end IS NULL ORDER BY id DESC LIMIT 1").fetchone()


def start_session(conn, key):
    """하나만 진행한다 — 다른 게 진행 중이면 먼저 끝낸다."""
    stop_session(conn)
    conn.execute("INSERT INTO sessions (key, start) VALUES (?, ?)",
                 (key, datetime.now(KST).isoformat(timespec="seconds")))
    log(conn, "session_start", key)


def add_worklog(conn, title, minutes, day=None):
    """한 일 기록 추가. day 를 비우면 오늘."""
    title, minutes = str(title).strip(), int(minutes)
    if not title or not 1 <= minutes <= 24 * 60:
        raise ValueError("무엇을 했는지와 1분~24시간 사이의 시간을 적어 주세요")
    day = day or datetime.now(KST).date().isoformat()
    date.fromisoformat(day)
    conn.execute("INSERT INTO worklog (day, title, minutes, created) VALUES (?, ?, ?, ?)",
                 (day, title, minutes, datetime.now(KST).isoformat(timespec="seconds")))
    log(conn, "worklog_add", None, title=title, minutes=minutes, day=day)


def delete_worklog(conn, wid):
    conn.execute("DELETE FROM worklog WHERE id = ?", (int(wid),))


def stop_session(conn):
    """진행 중인 기록을 끝내고 (키, 분) 을 돌려준다. 1분 미만은 버린다."""
    row = active_session(conn)
    if not row:
        return None
    t_end = datetime.now(KST).replace(microsecond=0)
    minutes = int((t_end - parse_dt(row["start"])).total_seconds() // 60)
    if minutes < 1:
        conn.execute("DELETE FROM sessions WHERE id = ?", (row["id"],))
        return None
    conn.execute("UPDATE sessions SET end = ?, minutes = ? WHERE id = ?", (t_end.isoformat(), minutes, row["id"]))
    log(conn, "session_end", row["key"], minutes=minutes)
    return row["key"], minutes


def prune_events(conn, days=365):
    """오래된 자동 기록 지우기 (하루 한 번, 전체 동기화 때). 지운 개수."""
    from datetime import timedelta
    n = conn.execute("DELETE FROM events WHERE ts < ?", ((now() - timedelta(days=days)).isoformat(),)).rowcount
    set_meta(conn, "events_pruned_at", now().isoformat())
    conn.commit()
    return n


def slots(conn, after=None, key=None):
    """직접 정한 할 시간 (after 보다 늦게 끝나는 것만)."""
    q, args = "SELECT * FROM slots WHERE 1", []
    if after is not None:
        q, args = q + " AND end > ?", args + [after.isoformat()]
    if key is not None:
        q, args = q + " AND key = ?", args + [key]
    return [dict(r) for r in conn.execute(q + " ORDER BY start", args)]


def add_slot(conn, key, start, end, part=0):
    cur = conn.execute("INSERT INTO slots (key, start, end, part, created) VALUES (?, ?, ?, ?, ?)",
                       (key, start.isoformat(), end.isoformat(), part, now().isoformat()))
    log(conn, "slot_set", key, start=start.isoformat(), end=end.isoformat(), part=part)
    return cur.lastrowid


def update_slot(conn, sid, start, end):
    row = conn.execute("SELECT key FROM slots WHERE id = ?", (sid,)).fetchone()
    if not row:
        raise ValueError("정한 시간이 없어졌어요 (화면을 새로 고쳐 주세요)")
    conn.execute("UPDATE slots SET start = ?, end = ? WHERE id = ?", (start.isoformat(), end.isoformat(), sid))
    log(conn, "slot_set", row["key"], start=start.isoformat(), end=end.isoformat(), id=sid)


def delete_slots(conn, key=None, sid=None):
    """하나(sid) 또는 그 일의 정한 시간 전부(key) → 다시 자동 배치."""
    if sid is not None:
        conn.execute("DELETE FROM slots WHERE id = ?", (sid,))
    elif key is not None:
        conn.execute("DELETE FROM slots WHERE key = ?", (key,))
    log(conn, "slot_cleared", key, id=sid)


def notes(conn):
    return {r["key"]: {"short": r["short"], "memo": r["memo"]} for r in conn.execute("SELECT * FROM task_notes")}


def set_note(conn, key, **fields):
    """short · memo 중 준 것만 바꾼다 (빈 글자면 지움)."""
    cur = conn.execute("SELECT short, memo FROM task_notes WHERE key = ?", (key,)).fetchone()
    short, memo = (cur["short"], cur["memo"]) if cur else (None, None)
    if "short" in fields:
        short = (fields["short"] or "").strip()[:40] or None
    if "memo" in fields:
        memo = (fields["memo"] or "").strip()[:4000] or None
    conn.execute("INSERT INTO task_notes (key, short, memo, updated) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET short = excluded.short, memo = excluded.memo, updated = excluded.updated",
                 (key, short, memo, now().isoformat()))
