// 개인 비서 대시보드 — VSCode 안 탭 담당 (작게: 판단은 엔진이 한다).
// - 저절로 열지 않는다 (2026-11-23 사용자가 정함). 어느 창이든 탭 줄 오른쪽 위 버튼 · 아래 상태 줄 '비서' · Ctrl+Alt+D 로 연다.
// - 엔진이 꺼져 있을 때 누르면: 비서 폴더 창이면 '비서: 자동 감시' 작업으로 켠 뒤 연다.
// - 10초마다 엔진에 '이 창이 살아 있음' + 이 창의 폴더를 알린다 (bin/pa open 요청은 비서 폴더 창이 가져감).
const vscode = require("vscode");

const EVERY = 10 * 1000;
const ENGINE_TASK = "비서: 자동 감시";
const ID = Math.random().toString(36).slice(2, 10);  // 이 VSCode 창의 id
let bar;

function base() {
  const u = vscode.workspace.getConfiguration("paDashboard").get("url") || "http://localhost:8765/";
  return u.endsWith("/") ? u : u + "/";
}

const folders = () => (vscode.workspace.workspaceFolders || []).map(f => f.uri.path);

function show() {  // Simple Browser 는 창마다 탭 하나를 다시 쓴다 (있으면 그 탭을 앞으로)
  return vscode.commands.executeCommand("simpleBrowser.show", base());
}

async function ping() {
  try {
    const r = await fetch(base() + "api/vscode?w=" + ID + "&f=" + encodeURIComponent(JSON.stringify(folders())), { cache: "no-store" });
    return r.ok ? await r.json() : null;
  } catch (e) {
    return null;  // 엔진 꺼짐
  }
}

function setBar(state) {
  bar.text = { on: "$(checklist) 비서", off: "$(circle-slash) 비서", starting: "$(sync~spin) 비서" }[state];
  bar.tooltip = { on: "비서 대시보드 열기 (Ctrl+Alt+D)", off: "비서 엔진이 꺼져 있음 — 눌러서 켜고 열기", starting: "비서 엔진을 켜는 중…" }[state];
}

async function poll() {
  const j = await ping();
  if (!j) {
    if (!bar.text.includes("sync")) setBar("off");
    return;
  }
  setBar("on");
  if (j.open) await show();  // bin/pa open (직접 연 것)
}

async function startEngine() {
  try {
    const t = (await vscode.tasks.fetchTasks()).find(x => x.name === ENGINE_TASK);
    if (!t) return false;
    await vscode.tasks.executeTask(t);
    return true;
  } catch (e) {
    return false;
  }
}

async function open() {
  if (await ping()) return show();
  if (!(await startEngine())) {
    vscode.window.showWarningMessage("비서 엔진이 꺼져 있어요 — 비서 폴더 창에서 Ctrl+Shift+P → 작업 실행 → '" + ENGINE_TASK + "'");
    return;
  }
  setBar("starting");
  for (let i = 0; i < 90; i++) {  // 엔진 서버가 뜰 때까지 (보통 몇 초)
    await new Promise(r => setTimeout(r, 1000));
    if (await ping()) { setBar("on"); return show(); }
  }
  setBar("off");
  vscode.window.showWarningMessage("엔진을 켰지만 아직 응답이 없어요 — 잠시 뒤 다시 눌러 주세요 (아래 터미널 '" + ENGINE_TASK + "' 참고)");
}

// 📌 창 앞으로 켜기/끄기 — 표시 파일은 WSL 의 ~/.claude/reveal-window-front (훅이 WSL 에서 돌기 때문).
// 이 확장은 Windows 쪽에서 돌므로 wsl.exe 로 만든다/지운다. 훅(front.ps1)이 없는 PC(친구 배포·리눅스)에선 버튼을 숨긴다.
const FLAG = '"$HOME/.claude/reveal-window-front"';
function wslSh(cmd) {
  if (process.platform !== "win32") return Promise.resolve(2);
  // 창의 WSL 배포판 이름 — env.remoteAuthority 는 실험 API 라 못 쓴다 (오류로 확장이 멈춤). 폴더 주소 wsl+Ubuntu 에서 읽는다
  const f = (vscode.workspace.workspaceFolders || [])[0];
  const m = /^wsl\+(.+)$/.exec((f && f.uri.authority) || "");
  const args = [...(m ? ["-d", decodeURIComponent(m[1])] : []), "-e", "sh", "-c", cmd];
  return new Promise(res => require("child_process").execFile("wsl.exe", args, { windowsHide: true, timeout: 15000 },
    e => res(e ? (typeof e.code === "number" ? e.code : 2) : 0)));
}

async function readFront() {
  const code = await wslSh('[ -f "$HOME/.claude/hooks/front.ps1" ] || exit 2; [ -f ' + FLAG + ' ]');
  vscode.commands.executeCommand("setContext", "paFront.available", code !== 2);
  vscode.commands.executeCommand("setContext", "paFront.on", code === 0);
}

async function setFront(on) {
  vscode.commands.executeCommand("setContext", "paFront.on", on);  // 버튼 바로 바꾸고, 실제 상태로 다시 맞춘다
  await wslSh(on ? "touch " + FLAG : "rm -f " + FLAG);
  await readFront();
  vscode.window.setStatusBarMessage(on ? "📌 Claude 대답이 끝나면 창이 맨 앞으로 나와요" : "Claude 대답이 끝나도 창은 그대로 둬요 (탭만 바뀜)", 3000);
}

function activate(context) {
  bar = vscode.window.createStatusBarItem("paDashboard.status", vscode.StatusBarAlignment.Right, 100);
  bar.name = "비서 대시보드";
  bar.command = "paDashboard.open";
  setBar("off");
  bar.show();
  context.subscriptions.push(bar, vscode.commands.registerCommand("paDashboard.open", open));
  // 🌐 VSCode 통합 브라우저 (Browser: Open Integrated Browser) — 탭 줄 오른쪽 위 · 상태 줄 · Ctrl+Alt+W
  const web = vscode.window.createStatusBarItem("paBrowser.status", vscode.StatusBarAlignment.Right, 99);
  web.name = "웹브라우저"; web.text = "$(globe)"; web.tooltip = "웹브라우저 열기 (Ctrl+Alt+W)"; web.command = "paBrowser.open";
  web.show();
  context.subscriptions.push(web, vscode.commands.registerCommand("paBrowser.open",
    () => vscode.commands.executeCommand("workbench.action.browser.open")));
  // 📌 Claude 대답이 끝나면 VSCode 창을 맨 앞으로 (~/.claude/hooks/reveal-tab.sh 가 보는 표시 파일, claude-front on/off 와 같음)
  context.subscriptions.push(
    vscode.commands.registerCommand("paFront.turnOn", () => setFront(true)),
    vscode.commands.registerCommand("paFront.turnOff", () => setFront(false)),
    vscode.window.onDidChangeWindowState(s => { if (s.focused) readFront(); }));  // 터미널에서 claude-front 로 바꿨을 때
  readFront();
  poll();
  const t = setInterval(poll, EVERY);
  context.subscriptions.push({ dispose: () => clearInterval(t) });
}

function deactivate() {}

module.exports = { activate, deactivate };
