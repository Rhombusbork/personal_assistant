"""HRA 제주대 모아보기(hra_companywork) 자동 수집이 잘 도는지 GitHub 에서 본다. (2026-12-01 사용자 요청)

- 공개 저장소라 토큰 없이 GitHub API 로 읽는다 (읽기만). 30분에 한 번까지.
- 문제가 있으면 meta 'hra_warnings' 에 남겨 TODAY.md·대시보드의 '확인 필요'에 띄운다.
  1) 수집 워크플로가 연 '자동 수집 실패' 이슈가 열려 있다
  2) 마지막 정기 수집이 실패했다
  3) 정기 수집이 STALE_H 시간 넘게 안 돌았다 (GitHub 가 예약 실행을 건너뛸 때)
- 인터넷이 안 되면 조용히 넘어간다 (지난 경고는 그대로).
"""
import json
import urllib.request
from datetime import datetime, timezone

from pa import db

REPO = "Rhombusbork/hra_companywork"
WORKFLOW = "collect.yml"
EVERY_MIN = 30
STALE_H = 9          # 하루 4번(07·12·17·22시) 도는 게 정상. 9시간 넘게 없으면 알림
ISSUE_TITLE = "자동 수집 실패"


def _get(path):
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "pa"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _kst(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()


def warnings(now=None):
    """→ 경고 문장 목록. GitHub 를 못 읽으면 None"""
    now = now or datetime.now(timezone.utc).astimezone()
    try:
        issues = _get(f"issues?state=open&per_page=20")
        runs = _get(f"actions/workflows/{WORKFLOW}/runs?per_page=5&event=schedule").get("workflow_runs", [])
    except Exception:
        return None
    out = []
    site = f"https://github.com/{REPO}"
    for i in issues:
        if ISSUE_TITLE in (i.get("title") or "") and "pull_request" not in i:
            out.append(f"HRA 모아보기: '{ISSUE_TITLE}' 이슈가 열려 있어요 ({_kst(i['updated_at']):%m/%d %H:%M} 갱신) — {i['html_url']} [ack:auto]")
            break
    done = [r for r in runs if r.get("status") == "completed"]
    if done and done[0].get("conclusion") == "failure" and not out:
        out.append(f"HRA 모아보기: 마지막 정기 수집({_kst(done[0]['created_at']):%m/%d %H:%M})이 실패했어요 — {done[0]['html_url']} [ack:auto]")
    if runs:
        last = _kst(runs[0]["created_at"])
        h = (now - last).total_seconds() / 3600
        if h > STALE_H:
            out.append(f"HRA 모아보기: 정기 수집이 {int(h)}시간째 안 돌았어요 (마지막 {last:%m/%d %H:%M}). "
                       f"GitHub 가 예약 실행을 건너뛰는 중일 수 있어요 — {site}/actions [ack:auto]")
    return out


def check(conn, force=False):
    """30분에 한 번 GitHub 를 보고 meta 'hra_warnings' 를 바꾼다. 경고 수를 돌려준다"""
    last = db.get_meta(conn, "hra_checked_at")
    now = datetime.now()
    if not force and last:
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < EVERY_MIN * 60:
                return None
        except ValueError:
            pass
    w = warnings()
    db.set_meta(conn, "hra_checked_at", now.isoformat(timespec="seconds"))
    if w is None:
        return None
    db.set_meta(conn, "hra_warnings", "\n".join(w))
    return len(w)


if __name__ == "__main__":
    print("\n".join(warnings() or ["(문제 없음 또는 못 읽음)"]))
