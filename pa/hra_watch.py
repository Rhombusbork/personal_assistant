"""HRA 제주대 모아보기(hra_companywork) 자동 수집이 잘 도는지 GitHub 에서 본다. (2026-12-01 사용자 요청)

- 공개 저장소라 토큰 없이 GitHub API 로 읽는다 (읽기만). 30분에 한 번까지.
- 문제가 있으면 meta 'hra_warnings' 에 남겨 TODAY.md·대시보드의 '확인 필요'에 띄운다.
  1) 수집 워크플로가 연 '자동 수집 실패' 이슈가 열려 있다
  2) 마지막 정기 수집이 실패했다
  3) 정기 수집이 STALE_H 시간 넘게 안 돌았다 (GitHub 가 예약 실행을 건너뛸 때)
- 인터넷이 안 되면 조용히 넘어간다 (지난 경고는 그대로).
- 새 문제는 Google Calendar '마감 알림' 캘린더에 2분 뒤 0분짜리 일정 + 알림으로도 넣는다 (휴대폰 캘린더 앱이 울림).
  문제 하나에 한 번만 (meta 'hra_alerted' 에 키를 남김). 2026-12-01 사용자 요청.
- 켜기: .env 의 PA_HRA_REPO (예: 소유자/hra_companywork). 비어 있으면 아무것도 안 한다 (배포받은 사람은 기본으로 꺼짐).
"""
import json
import os
import urllib.request
from datetime import datetime, timezone

from pa import db

WORKFLOW = "collect.yml"


def repo():
    """감시할 GitHub 저장소 '소유자/이름' (.env 의 PA_HRA_REPO). 없으면 '' → 꺼짐"""
    return os.environ.get("PA_HRA_REPO", "").strip()

EVERY_MIN = 30
STALE_H = 9          # 하루 4번(07·12·17·22시) 도는 게 정상. 9시간 넘게 없으면 알림
ISSUE_TITLE = "자동 수집 실패"
SCHOOL_STALE_H = 12   # 학교 공지(PC 수집)가 이만큼 묵으면 알림 (하루 4번 중 두 번 넘게 빠짐)


def _get(path):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo()}/{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "pa"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _kst(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()


def warnings(now=None):
    """→ 경고 문장 목록. GitHub 를 못 읽으면 None"""
    w = found(now)
    return None if w is None else [t for _, t in w]


def found(now=None):
    """→ [(키, 경고 문장)]. 키는 같은 문제를 두 번 알리지 않으려고 쓴다. GitHub 를 못 읽으면 None"""
    now = now or datetime.now(timezone.utc).astimezone()
    if not repo():
        return None
    try:
        issues = _get(f"issues?state=open&per_page=20")
        runs = _get(f"actions/workflows/{WORKFLOW}/runs?per_page=5&event=schedule").get("workflow_runs", [])
    except Exception:
        return None
    out = []
    site = f"https://github.com/{repo()}"
    for i in issues:
        if ISSUE_TITLE in (i.get("title") or "") and "pull_request" not in i:
            out.append((f"issue|{i['number']}", f"HRA 모아보기: '{ISSUE_TITLE}' 이슈가 열려 있어요 ({_kst(i['updated_at']):%m/%d %H:%M} 갱신) — {i['html_url']} [ack:auto]"))
            break
    done = [r for r in runs if r.get("status") == "completed"]
    if done and done[0].get("conclusion") == "failure" and not out:
        out.append((f"fail|{done[0]['id']}", f"HRA 모아보기: 마지막 정기 수집({_kst(done[0]['created_at']):%m/%d %H:%M})이 실패했어요 — {done[0]['html_url']} [ack:auto]"))
    # 12/1 부터 학교 공지는 PC 가 모은다. 사이트 데이터의 학교 수집 시각(school_at)이 SCHOOL_STALE_H 넘게 묵었으면 알림
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo()}/main/site/data/items.json", headers={"User-Agent": "pa"})
        with urllib.request.urlopen(req, timeout=20) as r:
            at = json.loads(r.read().decode("utf-8")).get("school_at")
        if at:
            h = (now - datetime.fromisoformat(at)).total_seconds() / 3600
            if h > SCHOOL_STALE_H:
                out.append((f"school|{at[:13]}", f"HRA 모아보기: 학교 공지가 {int(h)}시간째 안 바뀌었어요 (마지막 {datetime.fromisoformat(at):%m/%d %H:%M}). "
                            f"PC 수집 기록 personal_assistant/data/hra_collect.log [ack:auto]"))
    except Exception:
        pass
    if runs:
        last = _kst(runs[0]["created_at"])
        h = (now - last).total_seconds() / 3600
        if h > STALE_H:
            out.append((f"stale|{runs[0]['id']}", f"HRA 모아보기: 정기 수집이 {int(h)}시간째 안 돌았어요 (마지막 {last:%m/%d %H:%M}). "
                        f"GitHub 가 예약 실행을 건너뛰는 중일 수 있어요 — {site}/actions [ack:auto]"))
    return out


def check(conn, force=False):
    """30분에 한 번 GitHub 를 보고 meta 'hra_warnings' 를 바꾼다. 경고 수를 돌려준다"""
    if not repo():
        return None
    last = db.get_meta(conn, "hra_checked_at")
    now = datetime.now()
    if not force and last:
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < EVERY_MIN * 60:
                return None
        except ValueError:
            pass
    w = found()
    db.set_meta(conn, "hra_checked_at", now.isoformat(timespec="seconds"))
    if w is None:
        return None
    db.set_meta(conn, "hra_warnings", "\n".join(t for _, t in w))
    alerted = [k for k in (db.get_meta(conn, "hra_alerted") or "").split("\n") if k]
    new = [(k, t) for k, t in w if k not in alerted]
    if new:
        alert_calendar(new)          # 실패하면(구글 로그인 등) 예외 → 다음 확인 때 다시
        db.set_meta(conn, "hra_alerted", "\n".join((alerted + [k for k, _ in new])[-50:]))
    return len(w)


def alert_calendar(new, service=None):
    """'마감 알림' 캘린더에 지금(+2분) 울리는 0분짜리 일정. 휴대폰 Google Calendar 앱이 알려 준다"""
    from datetime import timedelta
    from pa.deadlines import REMIND_NAME, TZ
    from pa.gcal import get_or_create_calendar, get_service
    service = service or get_service()
    cal = get_or_create_calendar(service, REMIND_NAME, TZ)
    at = (datetime.now().astimezone() + timedelta(minutes=2)).isoformat(timespec="seconds")
    for k, t in new:
        text = t.replace(" [ack:auto]", "")
        head, _, link = text.partition(" — ")
        service.events().insert(calendarId=cal, body={
            "summary": "⚠️ " + head[:90],
            "start": {"dateTime": at, "timeZone": TZ}, "end": {"dateTime": at, "timeZone": TZ},
            "description": text,
            "transparency": "transparent",
            "extendedProperties": {"private": {"pa_source": "hra_alert", "pa_key": k}},
            "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
        }).execute()


if __name__ == "__main__":
    print("\n".join(warnings() or ["(문제 없음 또는 못 읽음)"]))
