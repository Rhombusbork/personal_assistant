"""HRA 제주대 모아보기 학교 사이트 수집을 이 PC 에서 돌린다. (2026-12-01 사용자 결정)

학교 사이트가 GitHub 러너 연결을 끊어서, 학교 공지·학식·학사일정·공고문 읽기는 PC 가 한다.
- 하루 4번(07:40 · 12:40 · 17:40 · 22:40). 엔진이 켜져 있을 때, 그 시각부터 3시간 안에 한 번.
  꺼져 있다가 켜지면 놓친 마지막 한 번만 돈다. GitHub 는 PC 가 5시간 안에 모았으면 건너뛴다.
- 실제 일은 ~/hra/companywork/collector/pc_collect.sh (따로 둔 worktree 에서 수집 → main 에 push).
  몇 분 걸려서 엔진을 막지 않게 따로 띄운다. 기록은 data/hra_collect.log.
- Claude 로 공고문 읽기(--ai)는 PC 대시보드가 열려 있을 때만 붙인다 (2026-11-26 규칙: 토큰 쓰는 일은 대시보드가 열려 있을 때만).
- 두 PC 를 같이 쓸 때는 일하는 PC 에서만 (pipeline._run 이 일하는 PC 에서만 부름).
- 실패하면 40분 뒤 한 번 더 (칸마다 한 번). 엔진이 꺼져 있을 때는 WSL systemd 타이머(~/.config/systemd/user/hra-collect.timer, 7·12·17·22시 55분)가
  bin/hra-collect-task → `--if-due` 로 대신 부른다 (Windows 작업 스케줄러는 이 PC 에서 실행이 안 돼서 지움).
- 마지막 결과가 실패면 meta 'hra_pc_warning' 에 남겨 '확인 필요'에 띄운다.
"""
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from pa import db

SCRIPT = Path.home() / "hra" / "companywork" / "collector" / "pc_collect.sh"
LOG = Path(__file__).resolve().parent.parent / "data" / "hra_collect.log"
SLOTS = [(7, 40), (12, 40), (17, 40), (22, 40)]
WINDOW_H = 3
RETRY_MIN = 40
_proc = {"p": None, "slot": None}


def due_slot(now, done_key):
    """지금 돌아야 할 칸의 키('2026-12-01 12:40'), 없으면 None. done_key 는 마지막으로 돈 칸"""
    for day in (now.date(), now.date() - timedelta(days=1)):
        for h, m in reversed(SLOTS):
            at = datetime(day.year, day.month, day.day, h, m)
            if at <= now:
                if now - at > timedelta(hours=WINDOW_H):
                    return None
                key = at.strftime("%Y-%m-%d %H:%M")
                return None if key == done_key else key
    return None


def _finish(conn):
    p = _proc["p"]
    if p is None or p.poll() is None:
        return
    rc = p.returncode
    _proc["p"] = None
    # 끊겨서 실패했으면 RETRY_MIN 분 뒤 같은 칸을 한 번 더 (칸마다 한 번). 수집기 안에서도 세 번씩 다시 하고 끝에 한 번 더 한다
    if rc != 0 and db.get_meta(conn, "hra_pc_retried") != _proc["slot"]:
        db.set_meta(conn, "hra_pc_retry_at", (datetime.now() + timedelta(minutes=RETRY_MIN)).isoformat(timespec="seconds"))
        db.set_meta(conn, "hra_pc_retried", _proc["slot"])
    warn = "" if rc == 0 else (f"HRA 모아보기: PC 수집({_proc['slot']})이 실패했어요 (코드 {rc}). "
                               f"기록은 personal_assistant/data/hra_collect.log [ack:auto]")
    db.set_meta(conn, "hra_pc_warning", warn)
    db.set_meta(conn, "hra_pc_result", f"{_proc['slot']} → {rc}")


def check(conn, ai=False, now=None):
    """때가 됐으면 수집을 띄운다. 띄웠으면 칸 키를 돌려준다"""
    _finish(conn)
    if _proc["p"] is not None or not SCRIPT.exists():
        return None
    now = now or datetime.now()
    key = due_slot(now, db.get_meta(conn, "hra_pc_slot"))
    retry = db.get_meta(conn, "hra_pc_retry_at")
    if key:
        db.set_meta(conn, "hra_pc_slot", key)
    elif retry and now >= datetime.fromisoformat(retry):
        db.set_meta(conn, "hra_pc_retry_at", "")
        key = db.get_meta(conn, "hra_pc_retried")   # 같은 칸을 한 번 더. _finish 가 이 칸은 이미 다시 했다고 보고 또 잡지 않는다
    if not key:
        return None
    LOG.parent.mkdir(exist_ok=True)
    out = open(LOG, "a", encoding="utf-8")
    _proc["p"] = subprocess.Popen(["bash", str(SCRIPT)] + (["--ai"] if ai else []),
                                  stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                  cwd=str(SCRIPT.parent.parent), start_new_session=True)
    _proc["slot"] = key
    return key
