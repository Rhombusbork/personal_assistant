"""HRA 제주대 모아보기 학교 사이트 수집을 이 PC 에서 돌린다. (2026-12-01 사용자 결정)

학교 사이트가 GitHub 러너 연결을 끊어서, 학교 공지·학식·학사일정·공고문 읽기는 PC 가 한다.
- 하루 4번(07:40 · 12:40 · 17:40 · 22:40). 엔진이 켜져 있을 때, 그 시각부터 3시간 안에 한 번.
  꺼져 있다가 켜지면 놓친 마지막 한 번만 돈다. GitHub 는 PC 가 5시간 안에 모았으면 건너뛴다.
- 실제 일은 ~/hra/companywork/collector/pc_collect.sh (따로 둔 worktree 에서 수집 → main 에 push).
  몇 분 걸려서 엔진을 막지 않게 따로 띄운다. 기록은 data/hra_collect.log.
- Claude 로 공고문 읽기(--ai)는 PC 대시보드가 열려 있을 때만 붙인다 (2026-11-26 규칙: 토큰 쓰는 일은 대시보드가 열려 있을 때만).
- 두 PC 를 같이 쓸 때는 일하는 PC 에서만 (pipeline._run 이 일하는 PC 에서만 부름).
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
    warn = "" if rc == 0 else (f"HRA 모아보기: PC 수집({_proc['slot']})이 실패했어요 (코드 {rc}). "
                               f"기록은 personal_assistant/data/hra_collect.log [ack:auto]")
    db.set_meta(conn, "hra_pc_warning", warn)
    db.set_meta(conn, "hra_pc_result", f"{_proc['slot']} → {rc}")


def check(conn, ai=False, now=None):
    """때가 됐으면 수집을 띄운다. 띄웠으면 칸 키를 돌려준다"""
    _finish(conn)
    if _proc["p"] is not None or not SCRIPT.exists():
        return None
    key = due_slot(now or datetime.now(), db.get_meta(conn, "hra_pc_slot"))
    if not key:
        return None
    db.set_meta(conn, "hra_pc_slot", key)
    LOG.parent.mkdir(exist_ok=True)
    out = open(LOG, "a", encoding="utf-8")
    _proc["p"] = subprocess.Popen(["bash", str(SCRIPT)] + (["--ai"] if ai else []),
                                  stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                  cwd=str(SCRIPT.parent.parent), start_new_session=True)
    _proc["slot"] = key
    return key
