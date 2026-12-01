"""평소 브라우저(Firefox·Edge·Chrome)에서 학교 로그인이 끊겨 있으면 비서가 대신 로그인한다 (2026-12-01 사용자가 정함).

학교 링크(jejunu.ac.kr)를 연 뒤 몇 초 동안 브라우저 창 제목을 본다:
  - "제주대학교 로그인" (Canvas 로그인 첫 화면) → '제주대학교 포털 로그인' 링크를 누름
  - "제주대학교 포털" 로그인 화면 → .env 의 PA_SCHOOL_ID·PA_SCHOOL_PW 를 넣고 [로그인]
  - 로그인이 되면 처음 열려던 링크를 다시 연다 (포털은 로그인 뒤 Canvas 첫 화면으로 보내므로)
로그인 화면이 안 뜨면(이미 로그인됨) 아무것도 안 한다. 화면은 Windows 접근성(UI Automation)으로 찾는다 (pa/autoplay.py 와 같은 방식).
계정은 명령줄이 아니라 PowerShell 의 표준 입력으로만 넘긴다. 실패하면 30분 동안 다시 시도하지 않는다 (계정 잠김 방지).
Windows·WSL 에서만 (리눅스·Mac 은 그냥 링크만 연다).
"""
import base64
import os
import subprocess
import threading
import time

from pa import osutil
from pa.config import ROOT

STAMP = ROOT / "data" / "weblogin.fail"
_GAP = 30 * 60
_LOCK = threading.Lock()

SCRIPT = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$uid = [Console]::In.ReadLine(); $pw = [Console]::In.ReadLine()
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
Add-Type -Name M -Namespace W -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);'
$A = [Windows.Automation.AutomationElement]
$T = [Windows.Automation.ControlType]
function Wins { $A::RootElement.FindAll([Windows.Automation.TreeScope]::Children, [Windows.Automation.Condition]::TrueCondition) |
  Where-Object { $_.Current.ClassName -in @('MozillaWindowClass', 'Chrome_WidgetWin_1') } }
function Find($w, $type) { $w.FindAll([Windows.Automation.TreeScope]::Descendants,
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, $type))) | Where-Object { -not $_.Current.IsOffscreen } }
function Front($w) { $h = [IntPtr]$w.Current.NativeWindowHandle
  if ([W.M]::IsIconic($h)) { [W.M]::ShowWindow($h, 9) | Out-Null; Start-Sleep -Milliseconds 600 }
  [W.M]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 300 }
function Keys($s) { ($s.ToCharArray() | ForEach-Object { if ('+^%~(){}[]'.Contains([string]$_)) { '{' + $_ + '}' } else { [string]$_ } }) -join '' }
function Press($e) { $p = $null
  if ($e.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $p.Invoke(); return }
  $e.SetFocus(); [Windows.Forms.SendKeys]::SendWait('{ENTER}') }
$submitted = $false; $seen = $false; $end = (Get-Date).AddSeconds(__WAIT__)
while ((Get-Date) -lt $end) {
  Start-Sleep -Milliseconds 1500
  $portal = Wins | Where-Object { $_.Current.Name.Contains('제주대학교 포털') -and $_.Current.Name.Contains('로그인') } | Select-Object -First 1
  $first = Wins | Where-Object { $_.Current.Name.Contains('제주대학교 로그인') } | Select-Object -First 1
  if ($submitted -or $seen) {
    if (-not $portal -and -not $first) { if ($submitted) { 'ok' } else { 'auto' }; exit }  # auto: 포털 로그인이 살아 있어 저절로 넘어감
    if ($submitted) { continue }
  }
  if ($first) {
    $seen = $true
    $link = Find $first $T::Hyperlink | Where-Object { $_.Current.Name.Contains('포털 로그인') } | Select-Object -First 1
    if ($link) { Front $first; Press $link; $end = (Get-Date).AddSeconds(30) }
    continue
  }
  if ($portal) {
    $seen = $true
    $edits = @(Find $portal $T::Edit)
    $id = $edits | Where-Object { $_.Current.AutomationId -eq 'userId' -or $_.Current.Name.Contains('아이디') } | Select-Object -First 1
    $pwbox = $edits | Where-Object { $_.Current.AutomationId -eq 'userPswd' -or $_.Current.IsPassword } | Select-Object -First 1
    if (-not $id -or -not $pwbox) { continue }
    Front $portal
    $id.SetFocus(); [Windows.Forms.SendKeys]::SendWait('^a'); [Windows.Forms.SendKeys]::SendWait((Keys $uid))
    $pwbox.SetFocus(); [Windows.Forms.SendKeys]::SendWait('^a'); [Windows.Forms.SendKeys]::SendWait((Keys $pw))
    [Windows.Forms.SendKeys]::SendWait('{ENTER}')
    $submitted = $true; $end = (Get-Date).AddSeconds(25)
  }
}
if ($submitted) { 'fail' } elseif ($seen) { 'stuck' } else { 'none' }
"""


def _school(url):
    return "jejunu.ac.kr" in (url or "")


def _account():
    from pa.config import load_env
    load_env()
    return os.environ.get("PA_SCHOOL_ID"), os.environ.get("PA_SCHOOL_PW")


def login_if_needed(url, wait=15, log=print):
    """링크를 연 직후 부른다. 'none'(이미 로그인) · 'ok'(로그인하고 다시 엶) · 'auto'(저절로 다시 로그인됨, 다시 엶) · 'fail' · 'stuck' · 'skip'."""
    if not (osutil.IS_WSL or osutil.IS_WINDOWS) or not _school(url) or "PYTEST_CURRENT_TEST" in os.environ:
        return "skip"
    uid, pw = _account()
    if not uid or not pw:
        return "skip"
    if STAMP.exists() and time.time() - STAMP.stat().st_mtime < _GAP:
        return "skip"
    if not _LOCK.acquire(blocking=False):  # 다른 링크에서 이미 로그인 중
        return "skip"
    try:
        enc = base64.b64encode(SCRIPT.replace("__WAIT__", str(int(wait))).encode("utf-16-le")).decode()
        exe = "powershell.exe" if osutil.IS_WSL else "powershell"
        r = subprocess.run([exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                           input=f"{uid}\n{pw}\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=wait + 90, **({"cwd": "/mnt/c"} if osutil.IS_WSL else {}))
        lines = (r.stdout or "").strip().splitlines()
        res = lines[-1] if lines else "fail"
    except (OSError, subprocess.TimeoutExpired):
        res = "fail"
    finally:
        _LOCK.release()
    if res == "auto":
        osutil.open_url(url)  # 로그인 화면을 거쳐 첫 화면으로 갔으니 원래 링크를 다시
    elif res == "ok":
        STAMP.unlink(missing_ok=True)
        osutil.open_url(url)
        log("🔑 브라우저 학교 로그인 — 다시 열었습니다")
    elif res in ("fail", "stuck"):
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.touch()
        log("⚠️ 브라우저 학교 로그인 실패 — 직접 로그인해 주세요 (30분 동안 다시 시도 안 함)")
    return res


def open_url(url, wait=False, log=print):
    """osutil.open_url + 학교 로그인이 끊겨 있으면 대신 로그인. wait=False 면 뒤에서 (대시보드·엔진)."""
    osutil.open_url(url)
    if not _school(url):
        return
    if wait:
        login_if_needed(url, log=log)
    else:
        threading.Thread(target=login_if_needed, args=(url,), kwargs={"log": log}, daemon=True).start()
