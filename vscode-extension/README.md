# 개인 비서 대시보드 (VSCode 확장)

대시보드를 VSCode 안 탭(Simple Browser)으로 연다.

- **열기 버튼**: 탭 줄 오른쪽 위 아이콘 · 아래 상태 줄 **비서** · `Ctrl+Alt+D` · 명령 팔레트 **비서: 대시보드 열기**.
  엔진이 꺼져 있으면 비서 폴더 창에서는 '비서: 자동 감시' 작업으로 켠 뒤 연다.
- **🌐 웹브라우저 버튼**: 탭 줄 오른쪽 위 지구본 · 상태 줄 지구본 · `Ctrl+Alt+W` → VSCode 통합 브라우저(Browser: Open Integrated Browser).
- **📌 창 앞으로 버튼**: 탭 줄 오른쪽 위 압정 — 꽂힌 압정이면 켜짐(Claude 대답이 끝나면 그 대화 탭으로 바뀌고 VSCode 창이 맨 앞으로), 빈 압정이면 꺼짐(탭도 창도 그대로).
  누를 때마다 바뀐다. WSL 의 `~/.claude/reveal-window-front` 를 만들고 지우는 것이라 터미널 `claude-front on/off` 와 같다.
  Stop 훅(`~/.claude/hooks/front.ps1`)이 있는 Windows+WSL PC 에서만 보인다.
- 저절로 열지 않는다 (VSCode 를 열 때도). 닫아도 다시 열지 않는다.

설치: 비서 폴더에서 `bin/pa vscode-ext` → VSCode 에서 `Ctrl+Shift+P` → **Developer: Reload Window**.
